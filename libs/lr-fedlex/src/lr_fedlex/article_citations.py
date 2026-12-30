"""How decisions cite one article of a federal act.

« Décisions qui appliquent cet article » searches the case law for the
citations of one article (``art. 429 CPP``) and confirms each passage
found with the citation parser. :func:`article_citation_forms` gives the
words of those citations, which the search engine matches as phrases
(no other word between them), in every language whatever the decision's
own::

    art. 429 CPP                    Art. 429 StPO
    art. 429 al. 1 CPP              Art. 429 Abs. 1 StPO
    art. 429 al. 1 let. c CPP       Art. 429 Abs. 1 lit. c StPO
    art. 429 cpv. 1 lett. c CPP     Art. 429 Abs. 1 Bst. c StPO
    art. 429 ss CPP                 Art. 429 ff. StPO
    art. 5 par. 1 CEDH              Art. 5 Ziff. 1 EMRK

The paragraphs and letters are the article's own (from the statute
index), so ``art. 42`` never matches ``art. 429`` and no word stands for
a number. The act is every abbreviation the catalogue resolves to it
(official ones in fr/de/it and aliases); an abbreviation it withholds
(``LPA``, a canton's act of the same name) is never searched.

What the parser treats as a cantonal act must not count either:
:data:`CANTONAL_SUFFIXES` are the words that, right after the act, make
it a canton's (``art. 27 Cst./VD``, ``art. 36 Cst-GE``, ``Cst.
genevoise``) and that the search engine can tell from other words; it
sees neither case nor punctuation, so the canton codes that are common
words (``NE``: « l'art. 429 CPP ne s'applique pas ») are left to the
parser, and the number of decisions the search matches is an upper bound
of those it confirms.

A decision taken before the article had its current meaning does not
count (:attr:`ArticleCitationForms.since`): before the act replaced the
act its abbreviation named (the CPP the cantonal codes, in 2011), or
before a revision gave the article's number to another provision
(:data:`RENUMBERED`: the general part of the Criminal Code in 2007, the
adult protection law of the Civil Code in 2013, the matrimonial property
in 1988, the accounting law of the Code of Obligations in 2013 ...).

:func:`article_references` is that confirmation: the citations of the
article in a passage, read by :func:`lr_fedlex.extract_references`. A
passage it does not confirm (``art. 36 Cst./GE``) is not shown.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from typing import Iterable, Sequence

from .articles import (
    ANNEX_WORDS,
    FINAL_TITLE,
    normalize_article,
    split_annex,
)
from .catalogue import ActCatalogue, FedlexAct, default_catalogue
from .references import StatuteReference, extract_references

__all__ = [
    "CANTONAL_SUFFIXES",
    "RENUMBERED",
    "ArticleCitationForms",
    "article_citation_forms",
    "article_references",
]

# Words before the article number, in fr/de/it ("l'art." loses its "l'").
_ARTICLE_WORDS: tuple[str, ...] = ("art.", "article", "Artikel", "articolo")
# "al. 1", "Abs. 1", "cpv. 1"; "ch. 1" / "Ziff. 1" / "n. 1" / "cifra 1"
# number the points of an article (art. 140 ch. 1 CP) and a treaty's
# paragraphs, "par. 1" and "§ 1" too (the § is no word of the index).
_PARAGRAPH_MARKERS: tuple[str, ...] = (
    "al.",
    "alinéa",
    "Abs.",
    "Absatz",
    "cpv.",
    "capoverso",
    "ch.",
    "Ziff.",
    "n.",
    "cifra",
)
_TREATY_MARKERS: tuple[str, ...] = ("par.", "paragraphe", "Ziff.", "ch.", "n.")
_LETTER_MARKERS: tuple[str, ...] = ("let.", "lit.", "Bst.", "lett.")
_FOLLOWING: tuple[str, ...] = ("ss", "s.", "ff.", "f.", "segg.", "seg.")
# The final title of the Civil Code: "art. 1 Tit. fin. CC", "Art. 1 SchlT
# ZGB".
_FINAL_TITLE_WORDS: tuple[str, ...] = ("Tit. fin.", "SchlT")

#: Words that make the act before them a canton's, as the search engine
#: sees them (lower case, without the dots or the slash): the adjectives
#: the parser knows and the canton codes that are no common word. ``ge``
#: is one (``Cst-GE`` fills the Geneva decisions), though a citation
#: right before a German word hyphenated at a line break (``StPO Ge-
#: mäss``) is then missed where the decision cites the article nowhere
#: else. The others are left to the parser, which reads their case and
#: punctuation: ``ne`` / ``so`` / ``ai`` / ``lu`` are words (« art. 429
#: CPP ne … », « lu en relation avec »), ``fr`` francs (``StPO). Fr.
#: 400``), ``be`` / ``ur`` start many hyphenated words (``Ur-teil``).
CANTONAL_SUFFIXES: tuple[str, ...] = (
    "ag",
    "ar",
    "bl",
    "bs",
    "ge",
    "gl",
    "gr",
    "ju",
    "nw",
    "ow",
    "sg",
    "sh",
    "sz",
    "tg",
    "ti",
    "vd",
    "vs",
    "zg",
    "zh",
    "cant",
    "cantonal",
    "cantonale",
    "gen",
    "genevoise",
    "vaudoise",
    "valaisanne",
    "fribourgeoise",
    "neuchâteloise",
    "neuchateloise",
    "jurassienne",
    "bernoise",
    "tessinoise",
    "zurichoise",
    "ticinese",
    "kantonal",
    "kantonale",
    "kantonalen",
    "kantonaler",
    "kantonales",
)

#: Articles whose number a revision gave to another provision, or whose
#: text a revision wrote anew: ``(sr, first, last, date)``, ``first`` and
#: ``last`` read as numbers (``731a`` is 731). A decision taken before
#: ``date`` citing one of them means the old provision, so it does not
#: count. Each is the revision's entry into force, from its RO/AS
#: reference; where several dates were possible, the later one:
#:
#: - SR 311.0, art. 1-110 and 333-392: the general part and the third book
#:   of the Criminal Code, revised on 1 January 2007 (RO 2006 3459): art.
#:   41 was the suspended sentence, art. 42 is now;
#: - SR 311.0, art. 137-172: the property offences, revised on 1 January
#:   1995 (Act of 17 June 1994, RO 1994 2290): art. 148 was fraud, it is
#:   now the misuse of a cheque or credit card;
#: - SR 311.0, art. 187-200: the sexual offences, revised on 1 October
#:   1992 (Act of 21 June 1991, RO 1992 1670): art. 187 was rape, it is
#:   now sexual acts with children;
#: - SR 210, art. 111-134: divorce, which took these numbers from the
#:   marriage ceremony and the nullity of marriage on 1 January 2000 (Act
#:   of 26 June 1998, RO 1999 1118);
#: - SR 210, art. 159-251: the effects of marriage and matrimonial
#:   property, revised on 1 January 1988 (Act of 5 October 1984, RO 1986
#:   122): the ordinary regime was the union of property, it is now the
#:   participation in acquired property;
#: - SR 210, art. 360-456: the adult protection law, which replaced
#:   guardianship on 1 January 2013 (RO 2011 725);
#: - SR 220, art. 727-731a and 772-827: the audit and the limited
#:   liability company, revised on 1 January 2008 (Act of 16 December 2005,
#:   RO 2007 4791);
#: - SR 220, art. 927-943: the commercial register, revised on 1 January
#:   2021 (Act of 17 March 2017, RO 2020 957);
#: - SR 220, art. 957-964: the accounting law, revised on 1 January 2013
#:   (Act of 23 December 2011, RO 2012 6679).
RENUMBERED: tuple[tuple[str, int, int, str], ...] = (
    ("311.0", 1, 110, "2007-01-01"),
    ("311.0", 137, 172, "1995-01-01"),
    ("311.0", 187, 200, "1992-10-01"),
    ("311.0", 333, 392, "2007-01-01"),
    ("210", 111, 134, "2000-01-01"),
    ("210", 159, 251, "1988-01-01"),
    ("210", 360, 456, "2013-01-01"),
    ("220", 727, 731, "2008-01-01"),
    ("220", 772, 827, "2008-01-01"),
    ("220", 927, 943, "2021-01-01"),
    ("220", 957, 964, "2013-01-01"),
)

_LATIN_RE = re.compile(r"^(?P<number>\d+[a-z]?)(?P<latin>[a-z]{3,})$")
_NUMBER_RE = re.compile(r"\d+")


@dataclass(frozen=True)
class ArticleCitationForms:
    """The words of the citations of one article.

    A citation is ``<article> <act>``, ``<article> <paragraph marker>
    <paragraph> <act>``, the same with ``<letter marker> <letter>`` before
    the act, ``<article> <following> <act>`` (``ss``, ``ff.``) and, in a
    treaty, ``<article> <paragraph> <act>`` (``art. 6 § 1 CEDH``). Each
    part is one of its values, matched as a phrase.

    Attributes
    ----------
    sr, article
        The act's SR number and the canonical article (``429``).
    articles
        The article as cited (``art. 429``, ``art. 269 bis``).
    acts
        The act's abbreviations (``CPP``, ``StPO``).
    paragraph_markers, paragraphs
        ``al.`` / ``Abs.`` / ``cpv.`` ... and the article's paragraphs.
    letter_markers, letters
        ``let.`` / ``lit.`` / ``Bst.`` / ``lett.`` and its letters.
    following
        ``ss`` / ``ff.`` / ``segg.``: the article and the following ones.
    bare_paragraphs
        Whether a paragraph may follow the article without a marker
        (``art. 6 § 1 CEDH``: the search engine drops the ``§``).
    designations
        For an act outside the curated ones, what designates it in a
        cantonal decision (``RS 172.220.1``, ``SR 172.220.1``, its
        titles): its abbreviation may be a canton's act's there, so a
        cantonal decision counts only when it also designates the federal
        act (as :func:`lr_fedlex.extract_references` reads a text that is
        not federal). Empty for the curated acts, which count anywhere.
    since
        The date (``YYYY-MM-DD``) from which the citation means this
        article: the act replaced the act its abbreviation named before
        (``2011-01-01`` for the CPP, which replaced the cantonal codes),
        or a revision gave the article's number to it (:data:`RENUMBERED`;
        ``2007-01-01`` for art. 41 CP). An earlier decision citing it
        means the old provision. Empty when there is none.
    treaty
        Whether the act is a treaty (the ECHR): the ECtHR's decisions cite
        no Swiss act, only treaties.
    """

    sr: str
    article: str
    articles: tuple[str, ...]
    acts: tuple[str, ...]
    paragraph_markers: tuple[str, ...] = ()
    paragraphs: tuple[str, ...] = ()
    letter_markers: tuple[str, ...] = ()
    letters: tuple[str, ...] = ()
    following: tuple[str, ...] = ()
    bare_paragraphs: bool = False
    designations: tuple[str, ...] = ()
    since: str = ""
    treaty: bool = False

    @property
    def examples(self) -> tuple[str, ...]:
        """The simplest citation with each abbreviation (``art. 429
        CPP``, ``art. 429 StPO``), to show what is searched."""
        return tuple(f"{self.articles[0]} {act}" for act in self.acts)


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    """Values without blanks or duplicates (ignoring case and dots)."""
    seen: dict[str, str] = {}
    for value in values:
        text = " ".join(str(value).split())
        key = text.casefold().replace(".", "")
        if text and key not in seen:
            seen[key] = text
    return tuple(seen.values())


def _article_words(article: str) -> tuple[str, ...]:
    """``429`` -> ``art. 429`` ...; ``269bis`` -> also ``art. 269 bis``;
    ``1`` -> also ``art. 1er``."""
    numbers = [article]
    latin = _LATIN_RE.match(article)
    if latin is not None:
        numbers.append(f"{latin['number']} {latin['latin']}")
    if article == "1":
        numbers.append("1er")
    return _unique(
        f"{word} {number}" for number in numbers for word in _ARTICLE_WORDS
    )


def _since(act: FedlexAct, article: str) -> str:
    """When citations of ``article`` (canonical) of ``act`` start meaning
    it (:attr:`ArticleCitationForms.since`)."""
    dates = [act.replaced_on] if act.replaced_on else []
    number = _NUMBER_RE.match(article)
    if number is not None and not article.endswith(f" {FINAL_TITLE}"):
        dates.extend(
            date
            for sr, first, last, date in RENUMBERED
            if sr == act.sr and first <= int(number[0]) <= last
        )
    return max(dates, default="")


def article_citation_forms(
    act: FedlexAct,
    article: str,
    paragraphs: Sequence[tuple[str, Sequence[str]]] = (),
    *,
    catalogue: ActCatalogue | None = None,
) -> ArticleCitationForms | None:
    """The words of the citations of ``article`` of ``act``.

    Parameters
    ----------
    act
        The act, from the catalogue.
    article
        The article (``429``, ``5a``, ``1 Tit. fin.``).
    paragraphs
        The article's paragraphs: ``(number, letters)`` pairs, e.g.
        ``[("1", ["a", "b", "c"]), ("2", []), ("3", [])]`` (the
        ``paragraphs`` of a ``StatuteArticle``).
    catalogue
        The catalogue the abbreviations must resolve in; the default one.

    Returns
    -------
    ArticleCitationForms or None
        ``None`` when the article is no article designation or the act
        has no abbreviation the catalogue resolves to it.
    """
    canonical = normalize_article(article)
    if canonical is None:
        return None
    catalogue = catalogue if catalogue is not None else default_catalogue()
    abbreviations = [
        abbreviation
        for abbreviation in act.all_abbreviations
        if not catalogue.ambiguous(abbreviation)
        and (found := catalogue.find(abbreviation)) is not None
        and found.sr == act.sr
    ]
    number = canonical
    if canonical.endswith(f" {FINAL_TITLE}"):
        number = canonical.removesuffix(f" {FINAL_TITLE}")
        abbreviations = [
            f"{title} {abbreviation}"
            for title in _FINAL_TITLE_WORDS
            for abbreviation in abbreviations
        ]
    base, annex = split_annex(canonical)
    if annex:
        number = base
        abbreviations = [
            f"{word} {annex} {abbreviation}"
            for word in ANNEX_WORDS.values()
            for abbreviation in abbreviations
        ]
    acts = _unique(abbreviations)
    if not acts:
        return None
    numbers = _unique(str(value) for value, _ in paragraphs)
    letters = _unique(
        str(letter) for _, values in paragraphs for letter in values
    )
    markers = _TREATY_MARKERS if act.is_treaty else _PARAGRAPH_MARKERS
    designations: tuple[str, ...] = ()
    if not act.is_curated:
        designations = _unique(
            [
                f"RS {act.sr}",
                f"SR {act.sr}",
                *(title for _, title in act.titles),
            ]
        )
    return ArticleCitationForms(
        sr=act.sr,
        article=canonical,
        articles=_article_words(number),
        acts=acts,
        paragraph_markers=markers if numbers else (),
        paragraphs=numbers,
        letter_markers=_LETTER_MARKERS if letters else (),
        letters=letters,
        following=_FOLLOWING,
        bare_paragraphs=act.is_treaty and bool(numbers),
        designations=designations,
        since=_since(act, canonical),
        treaty=act.is_treaty,
    )


def article_references(
    text: str | None, sr: str, article: str
) -> list[StatuteReference]:
    """The citations of ``article`` of the act ``sr`` in ``text``.

    The text is read as federal (:func:`lr_fedlex.extract_references`): a
    passage is too short to designate an act, and the search asked a
    cantonal decision for the designation already (see
    :attr:`ArticleCitationForms.designations`). A cantonal act of the same
    name (``art. 36 Cst./GE``) or an abbreviation the catalogue withholds
    is never the federal act; a range or a list counts when it starts at
    or lists the article (``art. 429-431 CPP``, ``art. 426 et 429 CPP``).
    """
    canonical = normalize_article(article)
    if canonical is None:
        return []
    return [
        reference
        for reference in extract_references(text, federal=True)
        if reference.sr == sr
        and normalize_article(reference.article) == canonical
    ]
