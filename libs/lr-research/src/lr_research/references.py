"""Statute references in the engine, read with :mod:`lr_fedlex.references`.

The planner writes legal bases as free text (``Art. 431 Abs. 2 StPO``,
``art. 429 cpv. 1 lett. c CPP``, ``art. 429 à 431 CPP``,
``Art. 1 SchlT ZGB``), and the memo cites articles in its prose. Parsing is
lr_fedlex's: one grammar for the whole project, with the acts of its
catalogue resolved to their SR number. This module only adds what that
grammar does not read, without a second grammar:

- forms rewritten, before parsing, to forms lr_fedlex reads (positions are
  mapped back): ``Article 5(5)(c) ECHR``, ``Article 5 paragraph 5``,
  ``art. 41 et seq. CO``, ``read with`` / ``in conjunction with``;
- an act written as its full name after a citation (``de la Convention
  européenne des droits de l'homme``, ``of the European Convention on Human
  Rights``, ``Conv. EDH``), or as a generic name kept as an unknown act
  (``Convention de Lugano``, ``loi sur la police``), so a citation of
  another convention is never taken for the ECHR.

It turns lr_fedlex's references into :class:`ArticleReference` values (one
per article, paragraph and letter; the articles inside a range are marked
``implied``) and formats citation labels for the memo.
:func:`find_references` with ``federal=False`` reads a text that is not
federal (a cantonal decision): an act generated from Fedlex then keeps
``sr=""`` unless the text gives its SR number or title, since its
abbreviation may be a cantonal act's (see :mod:`lr_fedlex.references`). The
planner's legal bases are read as federal references, unless they name a
Geneva act. ``canton`` is the canton of the text (the forum of the
research, a cantonal decision's court): with ``GE``, a bare abbreviation of
a Geneva act that names no federal act there is the Geneva act. A Geneva
reference has ``canton`` ``GE``, its rsGE number in ``sr`` and the Geneva
abbreviation in ``act``.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, replace

from lr_contracts.research import StatuteArticle
from lr_fedlex.articles import (
    ANNEX_WORDS,
    expand_article_range,
    normalize_article,
    split_annex,
)
from lr_fedlex.catalogue import find_act, normalize_act_key
from lr_fedlex.geneva import (
    geneva_act_designation,
    geneva_catalogue,
    split_canton,
)
from lr_fedlex.references import (
    ECHR_SR,
    StatuteReference,
    extract_references,
)
from lr_fedlex.references import parse_reference as parse_statute

__all__ = [
    "ArticleReference",
    "FoundReference",
    "act_variants",
    "canonical_act",
    "find_references",
    "format_label",
    "is_fully_parsed",
    "parse_reference",
    "parse_references",
    "same_act",
    "same_article",
    "same_cantonal_act",
    "same_reference_act",
]


@dataclass(frozen=True, slots=True)
class ArticleReference:
    """A parsed reference to one statute article.

    Parameters
    ----------
    act
        Canonical act abbreviation: the French abbreviation of the
        lr_fedlex catalogue (``CPP`` for ``StPO``), otherwise the act as
        written.
    article
        Canonical article designation (``429``, ``5a``, ``269bis``,
        ``1 Tit. fin.``).
    paragraph
        Paragraph (alinéa / Absatz / capoverso / §) number, or ``""``.
    letter
        Letter (let. / lit. / lett.), or ``""``.
    written_act
        The act exactly as written in the reference.
    sr
        SR number of the act when it is in the catalogue, the rsGE number of
        a Geneva act, else ``""``.
    implied
        For an article inside a cited range (``art. 429 à 431``: 430), which
        the text does not name itself.
    item
        Number of a numbered item (ch. / Ziff. / n. / cifra) named without a
        paragraph (``art. 128 ch. 3 CO``, ``Art. 83 lit. c Ziff. 2 BGG``),
        or ``""``. It is no paragraph, although some articles store their
        numbered points as paragraphs (``art. 197 ch. 2 Cst.``); see
        :func:`lr_research.statutes.check_subdivision`.
    canton
        ``GE`` for a Geneva act (``act`` is then its abbreviation and
        ``sr`` its rsGE number), ``""`` for federal law and acts that did
        not resolve.
    """

    act: str
    article: str
    paragraph: str = ""
    letter: str = ""
    written_act: str = ""
    sr: str = ""
    implied: bool = False
    item: str = ""
    canton: str = ""


@dataclass(frozen=True, slots=True)
class FoundReference:
    """Article references found in running text, with their position."""

    references: tuple[ArticleReference, ...]
    start: int
    end: int
    text: str


# Forms lr_fedlex does not read, rewritten to forms it reads before parsing:
# "Article 5(5)(c) ECHR", "Article 5 paragraph 5", "art. 41 et seq. CO",
# "read with" / "in conjunction with".
_REWRITE_RE = re.compile(
    r"(?P<paren>(?<=[\d)])\s?\((?P<number>\d{1,3})\))"
    r"|(?P<letter>(?<=[\d)])\s?\((?P<value>[a-z])\))"
    r"|(?P<paragraph>\bparagraphs?(?=\s+\d))"
    r"|(?P<sequel>\bet\s+s(?:eq|qq?)\b\.?)"
    r"|(?P<relation>\b(?:read\s+(?:together\s+)?with|in\s+conjunction\s+"
    r"with|taken\s+together\s+with)\b(?=\s*(?:the\s+)?art))",
    re.IGNORECASE,
)


def _rewrite(match: re.Match[str]) -> str:
    if match.group("paren"):
        return f" § {match.group('number')}"
    if match.group("letter"):
        return f" let. {match.group('value').lower()}"
    if match.group("paragraph"):
        return "paragrafo"
    if match.group("sequel"):
        return "ss"
    return "i.V.m."


@dataclass(frozen=True, slots=True)
class _Prepared:
    """A text rewritten for lr_fedlex, with the way back to the original."""

    text: str
    origin: tuple[int, ...]

    def span(self, start: int, end: int) -> tuple[int, int]:
        """The original span of ``prepared[start:end]``."""
        first = self.origin[start]
        last = self.origin[end - 1] + 1 if end > start else first
        return first, last


def _prepare(text: str) -> _Prepared:
    parts: list[str] = []
    origin: list[int] = []
    position = 0
    for match in _REWRITE_RE.finditer(text):
        parts.append(text[position : match.start()])
        origin.extend(range(position, match.start()))
        replacement = _rewrite(match)
        parts.append(replacement)
        # Every character of a replacement stands for the whole match.
        origin.extend([match.start()] * (len(replacement) - 1))
        origin.append(match.end() - 1)
        position = match.end()
    parts.append(text[position:])
    origin.extend(range(position, len(text)))
    origin.append(len(text))
    return _Prepared("".join(parts), tuple(origin))


# Full names of catalogue acts, as cited after an article.
_ACT_NAMES: dict[str, str] = {
    "code de procédure pénale suisse": "CPP",
    "code de procédure pénale": "CPP",
    "schweizerischen strafprozessordnung": "CPP",
    "schweizerische strafprozessordnung": "CPP",
    "strafprozessordnung": "CPP",
    "codice di diritto processuale penale svizzero": "CPP",
    "codice di procedura penale": "CPP",
    "code pénal suisse": "CP",
    "code pénal": "CP",
    "schweizerischen strafgesetzbuches": "CP",
    "strafgesetzbuches": "CP",
    "strafgesetzbuch": "CP",
    "codice penale svizzero": "CP",
    "codice penale": "CP",
    "code civil suisse": "CC",
    "code civil": "CC",
    "zivilgesetzbuches": "CC",
    "zivilgesetzbuch": "CC",
    "codice civile": "CC",
    "code des obligations": "CO",
    "obligationenrechts": "CO",
    "obligationenrecht": "CO",
    "codice delle obbligazioni": "CO",
    "constitution fédérale": "Cst.",
    "bundesverfassung": "Cst.",
    "costituzione federale": "Cst.",
    "code de procédure civile": "CPC",
    "zivilprozessordnung": "CPC",
    "codice di procedura civile": "CPC",
    "convention de sauvegarde des droits de l'homme et des libertés "
    "fondamentales": "CEDH",
    "convention de sauvegarde des droits de l'homme": "CEDH",
    "convention européenne des droits de l'homme": "CEDH",
    "conv. edh": "CEDH",
    "european convention on human rights": "CEDH",
    "convention for the protection of human rights and fundamental "
    "freedoms": "CEDH",
    "europäischen menschenrechtskonvention": "CEDH",
    "europäische menschenrechtskonvention": "CEDH",
    "convenzione europea dei diritti dell'uomo": "CEDH",
}
# Words that open the name of an act (« Convention de Lugano », « loi sur
# la police »): such a name is kept whole as an unknown act. A bare
# « Convention » is not the ECHR either (Lugano, the Hague conventions).
_GENERIC_WORDS = (
    "convention|konvention|convenzione|übereinkommen|pacte|pakt|patto|"
    "loi|gesetz|bundesgesetz|gesetzes|legge|ordonnance|verordnung|"
    "ordinanza|règlement|reglement|regolamento|code|codice|arrêté|"
    "constitution|verfassung|costituzione|accord|abkommen|accordo|"
    "traité|vertrag|trattato|protocole|protokoll|protocollo"
)
_APOSTROPHE = r"['\N{RIGHT SINGLE QUOTATION MARK}]"
_PREPOSITION = (
    rf"(?:de\s+la|de\s+l{_APOSTROPHE}|du|des|de|d{_APOSTROPHE}|der|"
    rf"dell{_APOSTROPHE}|della|del|dello|of\s+the|of)"
)


def _name_pattern(name: str) -> str:
    parts = []
    for char in name:
        if char == " ":
            parts.append(r"\s+")
        elif char == "'":
            parts.append(_APOSTROPHE)
        elif char == ".":
            parts.append(r"\.?\s*")
        else:
            parts.append(re.escape(char))
    return "".join(parts)


_NAMES = sorted(_ACT_NAMES, key=len, reverse=True)
_NAMES_RE = re.compile(
    rf"\s*,?\s*(?:{_PREPOSITION}\s*)?(?:"
    + "|".join(
        f"(?P<n{index}>{_name_pattern(name)})"
        for index, name in enumerate(_NAMES)
    )
    + r")(?![\wÀ-ÿ])",
    re.IGNORECASE,
)
_GENERIC_RE = re.compile(
    rf"\s*,?\s*(?:{_PREPOSITION}\s*)?(?P<name>(?:{_GENERIC_WORDS})"
    r"(?![\wÀ-ÿ]))",
    re.IGNORECASE,
)
# Words that continue a generic name: "Convention de Lugano", "loi sur la
# police", "Gesetz über die Polizei".
_NAME_WORD_RE = re.compile(
    rf"\s+(?P<word>[\wÀ-ÿ]+(?:{_APOSTROPHE}[\wÀ-ÿ]+)?|[dl]{_APOSTROPHE}[\wÀ-ÿ]+)"
)
_LINKS = frozenset(
    "de la le les l du des d sur contre relative relatif concernant über "
    "gegen zur zum vom die der das dem den di sulla sul contro on against "
    "of the".split()
)
_MAX_NAME_WORDS = 6


def _generic_name(text: str, start: int) -> tuple[str, int] | None:
    """A generic act name at ``start``: ``(name, end)`` or ``None``."""
    match = _GENERIC_RE.match(text, start)
    if match is None:
        return None
    name_start, end = match.start("name"), match.end("name")
    last_good = end
    words = 0
    while words < _MAX_NAME_WORDS:
        word = _NAME_WORD_RE.match(text, end)
        if word is None:
            break
        value = word.group("word")
        bare = re.sub(rf"^[dl]{_APOSTROPHE}", "", value.lower())
        linking = bare in _LINKS or value.lower() in _LINKS
        previous = text[last_good:end].split()
        after_link = bool(previous) and previous[-1].lower() in _LINKS
        if not (value[:1].isupper() or linking or after_link):
            break
        end = word.end()
        words += 1
        if not linking:
            last_good = end
    return text[name_start:last_good], last_good


def _with_act_name(text: str, reference: StatuteReference) -> StatuteReference:
    """Give an act-less reference the act named right after it."""
    if reference.act is not None:
        return reference
    named = _NAMES_RE.match(text, reference.end)
    if named is not None and named.lastgroup is not None:
        abbreviation = _ACT_NAMES[_NAMES[int(named.lastgroup[1:])]]
        act = find_act(abbreviation)
        return replace(
            reference,
            act=abbreviation,
            sr=act.sr if act else None,
            end=named.end(),
            text=text[reference.start : named.end()],
        )
    generic = _generic_name(text, reference.end)
    if generic is not None:
        name, end = generic
        return replace(
            reference,
            act=name,
            end=end,
            text=text[reference.start : end],
        )
    return reference


def _statute_references(
    text: str, federal: bool = True, canton: str = ""
) -> list[StatuteReference]:
    """lr_fedlex's references in ``text`` (prepared), acts completed."""
    return [
        _with_act_name(text, reference)
        for reference in extract_references(
            text, federal=federal, canton=canton
        )
    ]


def canonical_act(abbreviation: str) -> str:
    """The catalogue's French abbreviation (``StPO`` -> ``CPP``), the Geneva
    abbreviation of a Geneva designation (``LPA/GE``, ``E 5 10`` ->
    ``LPA``), or the act as written when no catalogue knows it."""
    act = find_act(abbreviation)
    if act is not None:
        return act.abbreviation("fr")
    local = geneva_act_designation(abbreviation or "")
    return local.abbreviation if local else (abbreviation or "").strip()


def same_act(first: str, second: str) -> bool:
    """Whether two act designations name the same act (any language)."""
    one, two = find_act(first), find_act(second)
    if one is not None and two is not None:
        return one.sr == two.sr
    return canonical_act(first).lower() == canonical_act(second).lower()


def same_reference_act(
    first: ArticleReference, second: ArticleReference
) -> bool:
    """Whether two parsed references name the same act.

    Two references with an SR number compare by it. A reference without one
    whose act the catalogue knows by that name was withheld by lr_fedlex: a
    generated abbreviation in a text that is not federal (``art. 12 LPers``
    in a Vaud decision is the canton's staff act). It is not the federal act
    of the same name, so it never matches a reference with an SR number.
    A Geneva reference matches the same Geneva act, and a reference left
    unresolved written with its abbreviation (``art. 62 LPA`` in a text
    whose canton was not known); never a federal one.
    """
    if first.canton or second.canton:
        if first.canton and second.canton:
            return first.canton == second.canton and first.sr == second.sr
        local, other = (first, second) if first.canton else (second, first)
        return not other.sr and same_cantonal_act(
            other.written_act or other.act, local.act, local.canton
        )
    if first.sr and second.sr:
        return first.sr == second.sr
    for withheld, other in ((first, second), (second, first)):
        if not withheld.sr and other.sr:
            written = withheld.written_act or withheld.act
            if find_act(written) is not None:
                return False
    return same_act(first.act, second.act)


def same_cantonal_act(written: str, abbreviation: str, canton: str) -> bool:
    """Whether an act as written (``LPA``, ``LPA/GE``, ``VRG/ZH``) names the
    act of ``abbreviation`` of ``canton``; an act written with another
    canton never does."""
    local = geneva_act_designation(written or "")
    if local is not None:
        return normalize_act_key(local.abbreviation) == normalize_act_key(
            abbreviation
        )
    base, named = split_canton(written or "")
    if named and named != canton:
        return False
    return bool(base) and normalize_act_key(base) == normalize_act_key(
        split_canton(abbreviation)[0]
    )


def same_article(first: str, second: str) -> bool:
    """Whether two article designations are the same (``335 bis`` =
    ``335bis``, ``1 SchlT`` = ``1 Tit. fin.``)."""
    one = normalize_article(first) or (first or "").strip().lower()
    two = normalize_article(second) or (second or "").strip().lower()
    return one.lower() == two.lower()


def _subdivisions(
    reference: StatuteReference,
) -> list[tuple[str, str, str]]:
    """``(paragraph, letter, item)`` of each subdivision ``reference``
    names."""
    paragraphs = list(reference.paragraphs) or (
        [reference.paragraph] if reference.paragraph else []
    )
    letters = list(reference.letters) or (
        [reference.letter] if reference.letter else []
    )
    if not paragraphs and reference.numbers:
        # "art. 128 ch. 3 CO", "Art. 83 lit. c Ziff. 2 BGG": a numbered
        # item, not a paragraph (a treaty's are paragraphs, read so by
        # lr_fedlex). Several items take no letter, as several paragraphs.
        items = list(reference.numbers)
        if len(items) == 1:
            return [("", letter, items[0]) for letter in letters] or [
                ("", "", items[0])
            ]
        return [("", "", item) for item in items]
    if not paragraphs:
        return [("", letter, "") for letter in letters] or [("", "", "")]
    if len(paragraphs) == 1:
        return [(paragraphs[0], letter, "") for letter in letters] or [
            (paragraphs[0], "", "")
        ]
    # "al. 1, al. 2 let. a et al. 5": which paragraph a letter belongs to
    # is not recorded, so the letters are not checked.
    return [(paragraph, "", "") for paragraph in paragraphs]


def _article_references(reference: StatuteReference) -> list[ArticleReference]:
    """One :class:`ArticleReference` per article, paragraph and letter."""
    if reference.act is None:
        return []
    written = reference.act.strip()
    # lr_fedlex resolved the act, or withheld it on purpose (a cantonal act
    # of the same name): the abbreviation is not looked up again.
    act = find_act(reference.sr) if reference.sr else None
    canonical = act.abbreviation("fr") if act else written
    sr = act.sr if act else ""
    canton = ""
    local = (
        geneva_catalogue().by_number(reference.cantonal_sr)
        if reference.cantonal_sr
        else None
    )
    if local is not None:
        canonical, sr, canton = local.abbreviation, local.number, "GE"
    if reference.article_end:
        articles = expand_article_range(
            reference.article, reference.article_end
        )
        ends = {reference.article, reference.article_end}
        return [
            ArticleReference(
                canonical,
                article,
                "",
                "",
                written,
                sr,
                article not in ends,
                canton=canton,
            )
            for article in articles
        ]
    return [
        ArticleReference(
            canonical,
            reference.article,
            paragraph,
            letter,
            written,
            sr,
            item=item,
            canton=canton,
        )
        for paragraph, letter, item in _subdivisions(reference)
    ]


def parse_references(text: str, canton: str = "") -> list[ArticleReference]:
    """Parse every article named in one reference string.

    Parameters
    ----------
    text
        A reference such as ``"art. 429 al. 1 let. c CPP"``,
        ``"Art. 429 bis 431 StPO"``, ``"art. 8 CEDH et 13 Cst."``,
        ``"CPP 429 al. 1"``, ``"Article 5(5) ECHR"`` or
        ``"art. 62 LPA/GE"``.
    canton
        The canton the reference is read in (the forum of the research):
        with ``GE``, ``"art. 4 LREC"`` is the Geneva act.

    Returns
    -------
    list[ArticleReference]
        One entry per article, paragraph and letter; empty when no article
        of an identifiable act is named.
    """
    prepared = _prepare(text or "").text
    references: list[ArticleReference] = []
    for reference in _statute_references(prepared, canton=canton):
        references += _article_references(reference)
    if not references:
        # "CPP 429 al. 1", "429 al. 1 CPP": no "art." before the number.
        single = parse_statute(prepared, canton=canton)
        if single is not None:
            references = _article_references(_with_act_name(prepared, single))
    return references


# A parenthesis holding words (a comment), not "(5)" or "(c)".
_COMMENT_RE = re.compile(r"\([^()]*[A-Za-zÀ-ÿ]{2,}[^()]*\)")


def is_fully_parsed(text: str) -> bool:
    """Whether every article number of ``text`` was read with its act."""
    prepared = _prepare(text or "").text
    spans = [
        (reference.start, reference.end)
        for reference in _statute_references(prepared)
        if reference.act is not None
    ]
    if not spans:
        single = parse_statute(prepared)
        if single is not None and single.act is not None:
            spans = [(single.start, single.end)]
    rest = list(prepared)
    for start, end in spans:
        rest[start:end] = " " * (end - start)
    return not re.search(r"\d", _COMMENT_RE.sub(" ", "".join(rest)))


def parse_reference(text: str, canton: str = "") -> ArticleReference | None:
    """Parse the first article named in ``text`` (``canton`` as for
    :func:`parse_references`).

    Returns
    -------
    ArticleReference | None
        The parsed reference, or ``None`` when ``text`` names no article of
        an identifiable act.
    """
    references = parse_references(text, canton)
    return references[0] if references else None


# A citation continued without its own "art." belongs to the one before:
# "art. 8 CEDH et 13 Cst." is one citation of two articles; "art. 8 CEDH et
# art. 13 Cst." are two.
_KEYWORD_RE = re.compile(r"art", re.IGNORECASE)


def find_references(
    text: str, *, federal: bool = True, canton: str = ""
) -> list[FoundReference]:
    """Find the article references made in running text.

    Only citations introduced by ``art.`` / ``Art.`` / ``article`` /
    ``Artikel`` / ``articolo`` and naming an act are returned; an article
    listed without its own ``art.`` (``art. 8 CEDH et 13 Cst.``) belongs to
    the citation before it.

    Parameters
    ----------
    text
        Markdown prose.
    federal
        Whether ``text`` is federal; see the module documentation.
    canton
        The canton of the text, or ``""``; see the module documentation.

    Returns
    -------
    list[FoundReference]
        In order of appearance, with their character span.
    """
    prepared = _prepare(text or "")
    groups: list[tuple[list[ArticleReference], int, int]] = []
    for reference in _statute_references(prepared.text, federal, canton):
        articles = _article_references(reference)
        if not articles:
            continue
        start, end = prepared.span(reference.start, reference.end)
        if groups and not _KEYWORD_RE.match(reference.text):
            members, first, _ = groups[-1]
            groups[-1] = (members + articles, first, end)
        else:
            groups.append((articles, start, end))
    return [
        FoundReference(tuple(members), start, end, text[start:end])
        for members, start, end in groups
    ]


def act_variants(reference: ArticleReference, canton: str = "") -> list[str]:
    """Return the act spellings to try against the statute port, best first.

    The canonical abbreviation first, then the spelling as written when it
    differs; a Geneva act by its rsGE number only, since the port reads a
    bare abbreviation as federal. With ``canton`` (the forum's), an act
    written without its canton that lr_fedlex left unresolved (no SR
    number: not an act of the catalogue, or one whose abbreviation a
    cantonal act may bear, such as ``LPers``) is first read as the canton's
    (``LPers/VD``), then as written. The statute port itself falls back
    across languages.
    """
    if reference.canton:
        return [reference.sr] if reference.sr else []
    variants: list[str] = []
    for value in (reference.act, reference.written_act):
        if value and value not in variants:
            variants.append(value)
    code = (canton or "").strip().upper()
    if code and not reference.sr:
        local = [
            f"{value}/{code}"
            for value in variants
            if split_canton(value)[1] is None
        ]
        variants = [*dict.fromkeys(local), *variants]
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
        ``"Art. 431 Abs. 2 StPO"`` or ``"Art. 5 par. 5 CEDH"``; a cantonal
        act carries its canton, ``"Art. 62 al. 1 LPA/GE"`` (``Cst-GE``
        already does), and its canton's sign, ``"§ 22 Abs. 1 VRG/ZH"``.
    """
    lang = article.lang if article.lang in _PARAGRAPH_LABELS else "fr"
    treaty = article.sr.startswith("0.") and (
        lang != "de" or article.sr == ECHR_SR
    )
    labels = _TREATY_PARAGRAPH_LABELS if treaty else _PARAGRAPH_LABELS
    sign = "§" if _numbers_by_paragraph_sign(article) else "Art."
    number, annex = split_annex(article.article)
    parts = [f"{sign} {number}"]
    if annex:
        parts.append(f"{ANNEX_WORDS.get(lang, 'annex')} {annex}")
    if paragraph:
        parts.append(f"{labels[lang]} {paragraph}")
    if letter:
        parts.append(f"{_LETTER_LABELS[lang]} {letter}")
    if article.act_abbr:
        parts.append(_with_canton(article.act_abbr, article.canton))
    return " ".join(parts)


# The cantons whose acts are divided into « § », not « Art. ».
_PARAGRAPH_SIGN_CANTONS = frozenset(
    {"AG", "BL", "BS", "LU", "SO", "SZ", "TG", "ZG", "ZH"}
)


def _numbers_by_paragraph_sign(article: StatuteArticle) -> bool:
    """Whether the act writes « § 22 »: an act of one of those cantons other
    than its constitution (« Art. 5 KV/ZH »), a concordat or an
    intercantonal agreement."""
    return (
        article.canton in _PARAGRAPH_SIGN_CANTONS
        and article.act_abbr.upper() not in {"KV", "CST"}
        and not re.search(
            r"verfassung|konkordat|interkantonal|vereinbarung",
            article.act_title,
            re.IGNORECASE,
        )
    )


def _with_canton(abbreviation: str, canton: str) -> str:
    """``LPA`` of Geneva -> ``LPA/GE``; ``Cst-GE`` stays as it is."""
    if not canton or abbreviation.upper().endswith(canton.upper()):
        return abbreviation
    return f"{abbreviation}/{canton}"
