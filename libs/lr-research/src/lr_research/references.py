"""Parse Swiss statute references such as ``art. 429 al. 1 let. c CPP``.

The planner writes legal bases as free text in French, German, Italian or
English (``Art. 431 Abs. 2 StPO``, ``art. 429 cpv. 1 lett. c CPP``,
``art. 5 par. 5 CEDH``, ``Article 5(5) ECHR``, ``art. 41 ss CO``), and the
memo mentions articles in its prose. This module turns both into
:class:`ArticleReference` values, finds article references inside running
text (:func:`find_references`), and formats labels back for the memo. It is
deliberately small and dependency-free; an unknown act passes through only
when it looks like an abbreviation (``LPol``, ``StGB``), so ordinary words
are never mistaken for acts.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field

from lr_contracts.research import StatuteArticle

__all__ = [
    "ArticleReference",
    "FoundReference",
    "act_variants",
    "canonical_act",
    "find_references",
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


@dataclass(frozen=True, slots=True)
class FoundReference:
    """Article references found in running text, with their position."""

    references: tuple[ArticleReference, ...]
    start: int
    end: int
    text: str


# Lower-cased abbreviation (trailing dot removed) -> canonical abbreviation.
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

# Full act names (lower-cased words, trailing dots removed) -> abbreviation.
# A bare "Convention" is deliberately absent: Lugano, the Convention against
# Torture or the Hague conventions are not the ECHR.
_ACT_NAMES: dict[str, str] = {
    "code de procédure pénale": "CPP",
    "code de procédure pénale suisse": "CPP",
    "strafprozessordnung": "CPP",
    "schweizerische strafprozessordnung": "CPP",
    "codice di procedura penale": "CPP",
    "codice di diritto processuale penale svizzero": "CPP",
    "code pénal": "CP",
    "code pénal suisse": "CP",
    "strafgesetzbuch": "CP",
    "schweizerisches strafgesetzbuch": "CP",
    "codice penale": "CP",
    "codice penale svizzero": "CP",
    "code civil": "CC",
    "code civil suisse": "CC",
    "zivilgesetzbuch": "CC",
    "codice civile": "CC",
    "code des obligations": "CO",
    "obligationenrecht": "CO",
    "codice delle obbligazioni": "CO",
    "constitution fédérale": "Cst.",
    "bundesverfassung": "Cst.",
    "costituzione federale": "Cst.",
    "conv edh": "CEDH",
    "convention européenne des droits de l'homme": "CEDH",
    "convention de sauvegarde des droits de l'homme": "CEDH",
    "convention de sauvegarde des droits de l'homme et des libertés "
    "fondamentales": "CEDH",
    "european convention on human rights": "CEDH",
    "europäische menschenrechtskonvention": "CEDH",
    "convenzione europea dei diritti dell'uomo": "CEDH",
    "code de procédure civile": "CPC",
    "zivilprozessordnung": "CPC",
    "codice di procedura civile": "CPC",
}
# Words that open the name of an act ("Convention de Lugano", "loi sur la
# police"): such names are kept whole as unknown acts.
_GENERIC_ACT_WORDS = {
    "convention",
    "konvention",
    "convenzione",
    "übereinkommen",
    "pacte",
    "pakt",
    "patto",
    "loi",
    "gesetz",
    "bundesgesetz",
    "legge",
    "ordonnance",
    "verordnung",
    "ordinanza",
    "règlement",
    "reglement",
    "regolamento",
    "code",
    "codice",
    "arrêté",
    "constitution",
    "verfassung",
    "costituzione",
    "accord",
    "abkommen",
    "accordo",
    "traité",
    "vertrag",
    "trattato",
    "protocole",
    "protokoll",
    "protocollo",
}
_PREPOSITIONS = {
    "de",
    "d'",
    "du",
    "des",
    "sur",
    "contre",
    "relative",
    "relatif",
    "concernant",
    "über",
    "gegen",
    "zur",
    "zum",
    "vom",
    "di",
    "sulla",
    "sul",
    "contro",
    "on",
    "against",
    "of",
}
_MAX_NAME_WORDS = max(len(name.split()) for name in _ACT_NAMES)

CANTONS = frozenset(
    "AG AI AR BE BL BS FR GE GL GR JU LU NE NW OW SG SH SO SZ TG TI UR VD "
    "VS ZG ZH".split()
)
# Cantonal constitutions are written "Cst./GE", "Cst.-VD", "KV/ZH".
_CONSTITUTIONS = {"cst", "kv", "cost"}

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
# Words that look like abbreviations but are never acts.
_NOT_ACTS = {
    "atf",
    "bge",
    "dtf",
    "tf",
    "bger",
    "jdt",
    "sj",
    "rjn",
    "chf",
    "eur",
    "ii",
    "iii",
    "iv",
    "vi",
}

_SUFFIX = (
    r"(?:bis|ter|quater|quinquies|sexies|septies|octies|nonies|novies"
    r"|decies)"
)
_TOKEN_RE = re.compile(
    rf"\d+(?:\s?{_SUFFIX}(?![a-zà-ÿ])|[a-z](?![a-zà-ÿ]))?"
    r"|n°|§|[A-Za-zÀ-ÿ'][A-Za-zÀ-ÿ'\-]*\.?"
    r"|[(),;/\-\N{EN DASH}]",
    re.IGNORECASE,
)
_ARTICLE_RE = re.compile(rf"^\d{{1,4}}(?:{_SUFFIX}|[a-z])?$")
_PARAGRAPH_RE = re.compile(rf"^\d{{1,3}}(?:{_SUFFIX}|[a-z])?$")
_LETTER_RE = re.compile(r"^[a-z](?:bis|ter)?$")
# A parenthesis holding words (a comment), not "(5)" or "(c)".
_COMMENT_RE = re.compile(r"\([^()]*[A-Za-zÀ-ÿ]{2,}[^()]*\)")
# An unknown act must look like an abbreviation: "LPol", "StGB", "LPA".
_ABBREVIATION_RE = re.compile(
    r"(?:[A-ZÄÖÜ][a-zäöüéè]*[A-Z][A-Za-zäöüéè]*|[A-Z]{2,})\.?"
)
# "art. 63 AIG i.V.m. art. 62 AIG": read as a list of articles.
_JOINT_RE = re.compile(
    r"\b(?:i\.\s?V\.\s?m\.?|iVm|in\s+Verbindung\s+mit|en\s+relation\s+"
    r"avec|en\s+lien\s+avec|in\s+combinato\s+disposto\s+con|in\s+"
    r"relazione\s+con|read\s+with|in\s+conjunction\s+with)",
    re.IGNORECASE,
)
_ANCHOR_RE = re.compile(
    r"\b(?:art(?:icles?|ikel|icol[oi]|t|s)?)\.?\s*(?=\d)", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class _Token:
    text: str
    start: int
    end: int
    gap: str = ""

    @property
    def key(self) -> str:
        return self.text.lower().rstrip(".")

    @property
    def is_number(self) -> bool:
        return self.text[:1].isdigit()

    @property
    def is_word(self) -> bool:
        return self.text[:1].isalpha() or self.text == "'"


def _tokens(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    previous = 0
    for match in _TOKEN_RE.finditer(text):
        gap = text[previous : match.start()]
        tokens.append(_Token(match.group(0), match.start(), match.end(), gap))
        previous = match.end()
    return tokens


def _normalise_number(token: str) -> str:
    return re.sub(r"\s+", "", token).lower()


def canonical_act(abbreviation: str) -> str:
    """Return the canonical form of an act abbreviation (``StPO`` → ``CPP``).

    Unknown abbreviations are returned unchanged.
    """
    key = abbreviation.strip().lower().rstrip(".")
    return _ACT_ALIASES.get(key, abbreviation.strip())


@dataclass
class _ArticleList:
    """What :func:`_parse_articles` has read so far."""

    items: list[tuple[str, str, str]] = field(default_factory=list)
    article: str = ""
    paragraph: str = ""
    letter: str = ""
    expect_range_end: bool = False
    # After "al. 1 et" / "Abs. 1-": the next number is a paragraph.
    next_paragraph: str = ""

    def flush(self) -> None:
        if self.article:
            self.items.append((self.article, self.paragraph, self.letter))
        self.article = self.paragraph = self.letter = ""

    def same_article(self, paragraph: str = "") -> None:
        """Close the current item and open another one of the same article."""
        article = self.article
        self.flush()
        self.article, self.paragraph = article, paragraph

    def paragraph_number(self, number: str) -> bool:
        """A paragraph after « al. 1 et » or « Abs. 1- »; ``False`` ends."""
        if not _PARAGRAPH_RE.match(number):
            return False
        if (
            self.next_paragraph == "range"
            and self.paragraph.isdigit()
            and number.isdigit()
        ):
            first = int(self.paragraph)
            for step in range(first + 1, min(int(number), first + 10) + 1):
                self.same_article(str(step))
        else:
            self.same_article(number)
        self.next_paragraph = ""
        return True

    def article_number(self, number: str) -> bool:
        """An article, or the end of a range of articles; ``False`` ends."""
        if self.expect_range_end and self.items and _ARTICLE_RE.match(number):
            first_text = self.items[-1][0]
            if first_text.isdigit() and number.isdigit():
                first, last = int(first_text), int(number)
                if 0 < last - first <= 5:
                    self.items.extend(
                        (str(n), "", "") for n in range(first + 1, last + 1)
                    )
                self.expect_range_end = False
                return True
        self.expect_range_end = False
        if not _ARTICLE_RE.match(number):
            return False
        self.flush()
        self.article = number
        return True


def _parse_articles(
    tokens: list[_Token], index: int
) -> tuple[list[tuple[str, str, str]], int]:
    """Parse an article list starting at ``index``.

    Returns the ``(article, paragraph, letter)`` triples and the index of the
    first token after the list.
    """
    state = _ArticleList()
    while index < len(tokens):
        token = tokens[index]
        key = token.key
        nxt = tokens[index + 1] if index + 1 < len(tokens) else None
        separator = key in _CONNECTORS or token.text in {",", ";"}
        if token.is_number and state.next_paragraph and state.article:
            if not state.paragraph_number(_normalise_number(token.text)):
                break
        elif token.is_number:
            if not state.article_number(_normalise_number(token.text)):
                break
        elif (
            key in _PARAGRAPH_MARKERS
            and state.article
            and nxt is not None
            and nxt.is_number
        ):
            if _PARAGRAPH_RE.match(_normalise_number(nxt.text)):
                state.paragraph = _normalise_number(nxt.text)
            index += 1
        elif key in _LETTER_MARKERS and state.article and nxt is not None:
            value = nxt.text.lower().rstrip(".")
            if _LETTER_RE.match(value):
                state.letter = value
                index += 1
        elif token.text == "(" and state.article and index + 2 < len(tokens):
            inner, closing = tokens[index + 1], tokens[index + 2]
            if closing.text != ")":
                break
            if inner.is_number and not state.paragraph:
                state.paragraph = _normalise_number(inner.text)
            elif _LETTER_RE.match(inner.text.lower()):
                state.letter = inner.text.lower()
            index += 2
        elif key in _SEQUELS or (
            key == "et" and nxt is not None and nxt.key == "seq"
        ):
            if key == "et":
                index += 1
        elif (
            separator
            and state.paragraph
            and not state.letter
            and nxt is not None
            and nxt.is_number
        ):
            # "art. 42 al. 1 et 2 CO": paragraphs, not articles.
            state.next_paragraph = "list"
        elif (
            token.text in {"-", "\N{EN DASH}"}
            and state.paragraph
            and not state.letter
        ):
            # "Art. 337 Abs. 1-3 OR"
            state.next_paragraph = "range"
        elif (separator or token.text == "/") and (
            nxt is not None and (nxt.is_number or nxt.key in _PREFIXES)
        ):
            state.flush()
        elif (
            separator
            and state.article
            and nxt is not None
            and nxt.key in _PARAGRAPH_MARKERS
        ):
            # "art. 431 al. 1, al. 2 et al. 3 CPP": another paragraph of the
            # same article.
            state.same_article()
        elif (
            separator
            and state.article
            and state.letter
            and nxt is not None
            and _LETTER_RE.match(nxt.text.lower().rstrip("."))
            and (index + 2 >= len(tokens) or not tokens[index + 2].is_number)
        ):
            # "let. a, b et c": another letter of the same paragraph.
            state.same_article(state.paragraph)
            state.letter = nxt.text.lower().rstrip(".")
            index += 1
        elif token.text in {"-", "\N{EN DASH}"} and state.article:
            state.flush()
            state.expect_range_end = True
        elif key not in _PREFIXES:
            break
        index += 1
    state.flush()
    return state.items, index


def _parse_act(
    tokens: list[_Token], index: int
) -> tuple[tuple[str, str] | None, int]:
    """Parse the act named at ``index``: ``((canonical, written), next)``."""
    while index < len(tokens) and tokens[index].key in _NAME_FILLERS:
        index += 1
    if index >= len(tokens) or not tokens[index].is_word:
        return None, index
    first = tokens[index]
    if first.key in _NOT_ACTS:
        return None, index
    if (
        first.key in _CONSTITUTIONS
        and index + 2 < len(tokens)
        and tokens[index + 1].text in {"/", "-", "\N{EN DASH}"}
        and tokens[index + 2].text.upper() in CANTONS
    ):
        written = first.text + tokens[index + 1].text + tokens[index + 2].text
        return (written, written), index + 3
    if "-" in first.key:
        head, _, tail = first.text.partition("-")
        if (
            head.lower().rstrip(".") in _CONSTITUTIONS
            and tail.upper() in CANTONS
        ):
            return (first.text, first.text), index + 1
    alias = _ACT_ALIASES.get(first.key)
    if alias:
        return (alias, first.text), index + 1
    limit = min(_MAX_NAME_WORDS, len(tokens) - index)
    for length in range(limit, 0, -1):
        words = tokens[index : index + length]
        if not all(word.is_word for word in words):
            continue
        name = " ".join(word.key for word in words)
        if name in _ACT_NAMES:
            written = " ".join(word.text for word in words)
            return (_ACT_NAMES[name], written), index + length
    if first.key in _GENERIC_ACT_WORDS:
        return _generic_name(tokens, index)
    if _ABBREVIATION_RE.fullmatch(first.text):
        return (first.text, first.text), index + 1
    return None, index


def _generic_name(
    tokens: list[_Token], index: int
) -> tuple[tuple[str, str], int]:
    """Read a generic act name: "Convention de Lugano", "loi sur la police"."""
    words = [tokens[index]]
    position = index + 1
    while position < len(tokens) and len(words) < 7:
        word = tokens[position]
        if not word.is_word or word.gap.strip():
            break
        previous = words[-1].key
        before = words[-2].key if len(words) > 1 else ""
        follows_preposition = previous in _PREPOSITIONS or (
            previous in _NAME_FILLERS and before in _PREPOSITIONS
        )
        if (
            word.text[:1].isupper()
            or word.key in _NAME_FILLERS
            or word.key in _PREPOSITIONS
            or follows_preposition
        ):
            words.append(word)
            position += 1
            continue
        break
    while len(words) > 1 and (
        words[-1].key in _NAME_FILLERS or words[-1].key in _PREPOSITIONS
    ):
        words.pop()
        position -= 1
    name = " ".join(word.text for word in words)
    return (name, name), position


@dataclass(frozen=True, slots=True)
class _Parsed:
    references: tuple[ArticleReference, ...]
    end: int
    complete: bool


def _parse(text: str) -> _Parsed:
    cleaned = (
        (text or "")
        .replace("\N{NO-BREAK SPACE}", " ")
        .replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    )
    cleaned = _JOINT_RE.sub(" et ", cleaned)
    tokens = _tokens(cleaned)
    if not tokens:
        return _Parsed((), 0, True)

    # Act-first notation: "CPP 429 al. 1".
    if (
        len(tokens) > 1
        and not tokens[0].is_number
        and tokens[0].key not in _PREFIXES
        and tokens[1].is_number
    ):
        act, _ = _parse_act(tokens, 0)
        items, end = _parse_articles(tokens, 1)
        if act is None or not items:
            return _Parsed((), 0, False)
        refs = tuple(
            ArticleReference(act[0], art, par, let, act[1])
            for art, par, let in items
        )
        rest = tokens[end:]
        return _Parsed(
            refs, tokens[end - 1].end, not any(t.is_number for t in rest)
        )

    index = 0
    references: list[ArticleReference] = []
    end = 0
    consumed = 0
    while index < len(tokens) and tokens[index].key in _PREFIXES:
        index += 1
    while True:
        items, after_items = _parse_articles(tokens, index)
        if not items:
            break
        act, after_act = _parse_act(tokens, after_items)
        if act is None:
            break
        references += [
            ArticleReference(act[0], art, par, let, act[1])
            for art, par, let in items
        ]
        consumed = after_act
        end = tokens[after_act - 1].end
        # Another group of articles of another act: "art. 8 CEDH et 13 Cst."
        following = after_act
        if following < len(tokens) and (
            tokens[following].key in _CONNECTORS
            or tokens[following].text in {",", ";"}
        ):
            following += 1
            while (
                following < len(tokens) and tokens[following].key in _PREFIXES
            ):
                following += 1
            if following < len(tokens) and tokens[following].is_number:
                index = following
                continue
        break
    rest = tokens[consumed:] if references else tokens
    return _Parsed(tuple(references), end, not any(t.is_number for t in rest))


def parse_references(text: str) -> list[ArticleReference]:
    """Parse every article named in one reference string.

    Parameters
    ----------
    text
        A reference such as ``"art. 429 al. 1 let. c CPP"``,
        ``"Art. 429 und 431 StPO"``, ``"art. 8 CEDH et 13 Cst."`` or
        ``"Article 5(5) ECHR"``.

    Returns
    -------
    list[ArticleReference]
        One entry per article (empty when no act or article is found).
    """
    return list(_parse(_COMMENT_RE.sub(" ", text or "")).references)


def is_fully_parsed(text: str) -> bool:
    """Whether no article number of ``text`` was left unparsed."""
    return _parse(_COMMENT_RE.sub(" ", text or "")).complete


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


def find_references(text: str) -> list[FoundReference]:
    """Find the article references made in running text.

    Only references introduced by ``art.`` / ``Art.`` / ``article`` /
    ``Artikel`` / ``articolo`` and naming an act are returned.

    Parameters
    ----------
    text
        Markdown prose.

    Returns
    -------
    list[FoundReference]
        In order of appearance, with their character span.
    """
    found: list[FoundReference] = []
    position = 0
    for match in _ANCHOR_RE.finditer(text or ""):
        if match.start() < position:
            continue
        line_end = text.find("\n", match.start())
        stop = len(text) if line_end < 0 else line_end
        window = text[match.start() : min(stop, match.start() + 240)]
        parsed = _parse(window)
        if not parsed.references:
            continue
        end = match.start() + parsed.end
        if text[end - 1] == "." and not re.search(
            r"\b(?:Cst|Cost|Conv)\.$", text[match.start() : end]
        ):
            end -= 1  # the sentence's full stop, not part of the act
        found.append(
            FoundReference(
                parsed.references,
                match.start(),
                end,
                text[match.start() : end],
            )
        )
        position = end
    return found


def act_variants(reference: ArticleReference) -> list[str]:
    """Return the act spellings to try against the statute port, best first.

    The canonical abbreviation first, then the spelling as written when it
    differs. The statute port itself falls back across languages.
    """
    variants: list[str] = []
    for value in (reference.act, reference.written_act):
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
