"""Cantonal law of Neuchâtel: the Recueil systématique (RSN) on rsn.ne.ch.

Neuchâtel publishes its systematic collection on ``rsn.ne.ch`` as pages
exported from Word, in windows-1252, under ``/DATA/`` (the only part of
the host its ``robots.txt`` allows; :data:`RSN_HOST`):

* ``/DATA/program/books/rsne/toc.htm``: the systematic table, one row per
  act in force (a PDF link, ``htm/<number>.htm`` and the title, with the
  abbreviation in parentheses and the adoption date), the rows of
  categories and references between them (« Voir sous ... ») having no
  link (:func:`parse_rsn_listing`);
* ``/DATA/program/books/rsne/htm/<number>.htm``: one act, in French
  (:func:`parse_rsn_act`). Its Word styles carry its structure:

  - the header: the title ``xNom`` (« Loi<br>sur la procédure
    administrative (LPA) »), the adoption date ``xDateAdoption`` and the
    date of the text, ``xEdition`` (« État au 1er janvier 2026 »);
  - headings ``xTitre`` and ``xChapitre``, each named by the
    ``xNomChapitre`` after it, and ``xSection``, outermost first;
  - the marginal note ``xMarginale`` before its article, a sub-note
    ``xMarginaleRetrait`` (« A. absolues ») under it; a few notes are
    Word text frames (a ``<table hspace>``) instead;
  - an article: its label in bold (« Art. 16a », « Article premier »,
    a repealed group « Art. 42 à Art. 48 »), then its first paragraph;
    paragraphs open with their number in ``<sup>``; list items
    ``xRetrait1a`` / ``xRetrait1s`` (« a) », « 1. »), nested items
    ``xRetrait2a``, which are written into their item's text;
  - a repealed article keeps its label and a footnote call, or reads
    « Abrogé »;
  - the amended text of other acts (``xCitation``, in an annex), the
    promulgation, the transitional provisions of amending acts (unnumbered)
    and the table of contents after the articles are not articles.

Footnote calls (``<a href="#_ftn9">[9]</a>``) are dropped from the text and
the notes at the end ignored.

The acts become :class:`lr_fedlex.CantonalActImport` (see
:mod:`lr_fedlex.cantonal`), read by :class:`RsnSource`.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import quote

from lr_contracts import StatuteParagraph

from .articles import LATIN_SUFFIXES, normalize_article
from .cantonal import (
    REPEALED_RE,
    CantonalAct,
    CantonalActImport,
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalParseError,
    CantonalSourceError,
    unique_articles,
)
from .parser import ParsedArticle, render_item

__all__ = [
    "RSN_HOST",
    "RSN_INDEX_URL",
    "RsnSource",
    "parse_rsn_act",
    "parse_rsn_listing",
    "rsn_page",
]

#: The host of Neuchâtel's systematic collection.
RSN_HOST = "rsn.ne.ch"
_BOOK = f"https://{RSN_HOST}/DATA/program/books/rsne"
#: The systematic table: every act in force.
RSN_INDEX_URL = f"{_BOOK}/toc.htm"
#: The pages' encoding.
RSN_ENCODING = "cp1252"
_CANTON = "NE"

_SPACE_RE = re.compile(r"\s+")
_ROW_RE = re.compile(r"<tr\b.*?</tr>", re.DOTALL | re.IGNORECASE)
_CELL_RE = re.compile(r"<td\b.*?</td>", re.DOTALL | re.IGNORECASE)
_HTM_LINK_RE = re.compile(r"""href=["']?htm/([^"'>\s]+?)\.htm""", re.I)
_PDF_LINK_RE = re.compile(r"""href=["']?pdf/([^"'>\s]+?)\.pdf""", re.I)
_LATIN = "|".join(sorted((*LATIN_SUFFIXES, "nonies"), key=len, reverse=True))
_NUMBER = rf"(?:premier|\d+(?:\s?[a-z](?![a-z]))?(?:\s?(?:{_LATIN}))?)"
# « Art. 16a », « Article premier », « Art. 42 à Art. 48 ».
_LABEL_RE = re.compile(
    rf"^\s*Art(?:icle|\.)\s*(?P<first>{_NUMBER})"
    rf"(?:\s*(?:à|au|-|\u2013|et)\s*(?:Art(?:icle|\.)\s*)?(?P<last>{_NUMBER}))?"
    r"\s*\.?",
    re.IGNORECASE,
)
# « a) », « 1. », « 1° », « - » at the start of a list item.
_ITEM_LABEL_RE = re.compile(
    r"^\s*(?:(?P<label>[a-z]{1,2}|\d+[a-z]?|[ivxlc]+)\s*[).°]|[-\u2013\u2014\u2022])\s*",
    re.IGNORECASE,
)
_EDITION_RE = re.compile(
    r"[EÉ]tat\s+au\s+(?P<day>\d{1,2})\s*(?:er)?\s+(?P<month>[a-zéû]+)\s+"
    r"(?P<year>\d{4})",
    re.IGNORECASE,
)
_MONTHS = {
    "janvier": 1,
    "février": 2,
    "fevrier": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "août": 8,
    "aout": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "décembre": 12,
    "decembre": 12,
}
_ABBREVIATION_RE = re.compile(r"\(([^()]{1,24})\)\s*(?:,|$)")
_TOC_RE = re.compile(r"^TABLE\s+DES\s+MATI[EÈ]RES\b", re.IGNORECASE)

# The heading styles, outermost first, and the style naming the last one.
_LEVELS = {"xtitre": 1, "xchapitre": 2, "xsection": 3}
_NAMES = frozenset({"xnomchapitre", "xnomtitre", "xnomsection"})
_NOTE = "xmarginale"
_SUB_NOTE = "xmarginaleretrait"
# Styles that are never an article's text.
_SKIPPED = frozenset(
    {
        "xnom",
        "xedition",
        "xdateadoption",
        "xitalique",
        "xvu",
        "msofootnotetext",
    }
)


def _clean(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    return _SPACE_RE.sub(" ", text).strip()


# Listing ---------------------------------------------------------------------


def _cell_text(fragment: str) -> str:
    collector = _TextCollector()
    collector.feed(fragment)
    collector.close()
    return _clean("".join(collector.parts))


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag == "br":
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def parse_rsn_listing(page: str) -> tuple[CantonalListing, ...]:
    """The acts of the RSN's systematic table, in its order.

    A row with a link to an act's page is an act; the rows of categories
    and of references (« Voir sous ... ») have none. A row with a PDF only
    is listed as not ``structured``.

    Raises
    ------
    CantonalParseError
        When the page lists no act.
    """
    acts: dict[str, CantonalListing] = {}
    for row in _ROW_RE.findall(page or ""):
        link = _HTM_LINK_RE.search(row)
        found = link or _PDF_LINK_RE.search(row)
        if found is None:
            continue
        number = found.group(1).strip()
        cells = [_cell_text(cell) for cell in _CELL_RE.findall(row)]
        title = next(
            (
                text
                for text in reversed(cells)
                if text and text != number and not text.startswith(number)
            ),
            "",
        )
        acts.setdefault(
            number,
            CantonalListing(
                number=number, title=title, structured=link is not None
            ),
        )
    if not acts:
        raise CantonalParseError("not the RSN's systematic table")
    return tuple(acts.values())


# Act page --------------------------------------------------------------------


@dataclass(slots=True)
class _Block:
    """One paragraph of the page: its style, text runs and place.

    ``runs`` are ``(text, bold, sup)``; ``frame`` is true inside a Word
    text frame (a marginal note); ``cells`` holds a table row's cells.
    """

    style: str
    runs: list[tuple[str, bool, bool]] = field(default_factory=list)
    in_table: bool = False
    frame: bool = False
    cells: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        return _clean("".join(text for text, _, _ in self.runs))


class _ActPage(HTMLParser):
    """The paragraphs of an act page, footnote calls and notes left out,
    and the rows of its tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[_Block] = []
        self._block: _Block | None = None
        self._bold = 0
        self._sup = 0
        self._anchors: list[bool] = []
        self._divs: list[bool] = []
        self._tables: list[bool] = []
        self._cells: list[str] | None = None
        self._cell: list[str] | None = None

    @property
    def _skipping(self) -> bool:
        return any(self._anchors) or any(self._divs)

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "div":
            self._divs.append(values.get("id", "").startswith("ftn"))
        elif tag == "a":
            self._anchors.append(values.get("href", "").startswith("#_ftn"))
        elif tag == "table":
            self._tables.append("hspace" in values)
        elif tag == "tr" and self._tables and not self._tables[-1]:
            self._cells = []
        elif tag == "td" and self._cells is not None:
            self._cell = []
        elif tag == "p" and not self._skipping:
            self._block = _Block(
                style=values.get("class", "").lower(),
                in_table=bool(self._tables),
                frame=any(self._tables),
            )
        elif tag in ("b", "strong"):
            self._bold += 1
        elif tag == "sup":
            self._sup += 1
        elif tag == "br":
            self._data(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "div" and self._divs:
            self._divs.pop()
        elif tag == "a" and self._anchors:
            self._anchors.pop()
        elif tag == "table" and self._tables:
            self._tables.pop()
        elif tag == "td" and self._cell is not None:
            if self._cells is not None:
                self._cells.append(_clean("".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._cells is not None:
            if any(self._cells):
                self.blocks.append(
                    _Block(style="row", cells=tuple(self._cells))
                )
            self._cells = None
        elif tag == "p" and self._block is not None:
            self.blocks.append(self._block)
            self._block = None
        elif tag in ("b", "strong") and self._bold:
            self._bold -= 1
        elif tag == "sup" and self._sup:
            self._sup -= 1

    def handle_data(self, data: str) -> None:
        self._data(data)

    def _data(self, data: str) -> None:
        if self._skipping:
            return
        if self._block is not None:
            self._block.runs.append((data, self._bold > 0, self._sup > 0))
        if self._cell is not None:
            self._cell.append(data)


@dataclass(slots=True)
class _Paragraph:
    number: str
    text: str
    letters: list[tuple[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class _Article:
    numbers: tuple[str, ...]
    heading: str
    notes: tuple[str, ...]
    section_path: tuple[str, ...]
    paragraphs: list[_Paragraph] = field(default_factory=list)


def _repealed(text: str) -> bool:
    return bool(REPEALED_RE.match(text.rstrip(" ;,:")))


def _label(
    block: _Block,
) -> tuple[tuple[str, ...], list[tuple[str, bool, bool]]]:
    """The article numbers of a paragraph opening with a bold label, and
    the runs after it; ``()`` when it opens with none."""
    bold: list[str] = []
    for text, is_bold, _ in block.runs:
        if is_bold:
            bold.append(text)
        elif text.strip():
            break
        else:
            bold.append(text)
    prefix = "".join(bold)
    if not prefix.strip():
        return (), block.runs
    match = _LABEL_RE.match(prefix.replace("\u00a0", " "))
    if match is None:
        return (), block.runs
    first = _designation(match.group("first"))
    if not first:
        return (), block.runs
    numbers: tuple[str, ...] = (first,)
    last = _designation(match.group("last") or "")
    if last and last != first:
        numbers = _range(first, last)
    # Drop the label's characters from the runs.
    consumed = match.end()
    rest: list[tuple[str, bool, bool]] = []
    for text, is_bold, sup in block.runs:
        if consumed >= len(text):
            consumed -= len(text)
            continue
        rest.append((text[consumed:], is_bold, sup))
        consumed = 0
    return numbers, rest


def _designation(written: str) -> str:
    written = written.strip()
    if written.casefold() == "premier":
        return "1"
    return normalize_article(written) or ""


def _range(first: str, last: str) -> tuple[str, ...]:
    """``42`` to ``48`` every number between; other ranges their ends."""
    if first.isdigit() and last.isdigit() and int(first) < int(last):
        return tuple(str(n) for n in range(int(first), int(last) + 1))
    return (first, last)


def _opening(
    runs: list[tuple[str, bool, bool]],
) -> tuple[str, str]:
    """The paragraph number in ``<sup>`` the runs open with, and the
    text."""
    index = 0
    while index < len(runs) and not runs[index][0].strip():
        index += 1
    number: list[str] = []
    while index < len(runs) and runs[index][2]:
        number.append(runs[index][0])
        index += 1
    text = _clean("".join(text for text, _, _ in runs[index:]))
    return _clean("".join(number)).replace(" ", ""), text


def _item(text: str) -> tuple[str, str]:
    match = _ITEM_LABEL_RE.match(text)
    if match is None:
        return "", text
    return (match.group("label") or ""), text[match.end() :].strip(" |")


class _Reader:
    """Walks the paragraphs of an act page and builds its articles."""

    def __init__(self) -> None:
        self.articles: list[_Article] = []
        self.path: list[tuple[int, str]] = []
        self.named = True
        self.note = ""
        self.pending: tuple[str, tuple[str, ...]] | None = None
        self.current: _Article | None = None

    def heading(self, style: str, text: str) -> None:
        self.current = None
        if style in _LEVELS:
            level = _LEVELS[style]
            self.path = [entry for entry in self.path if entry[0] < level]
            self.path.append((level, text))
            self.named = False
            self.note = ""
            self.pending = None
        elif not self.named and self.path:
            level, label = self.path[-1]
            self.path[-1] = (level, f"{label} {text}")
            self.named = True
        else:
            level = self.path[-1][0] + 1 if self.path else 1
            self.path.append((level, text))
            self.named = True

    def marginal(self, text: str, *, sub: bool) -> None:
        self.current = None
        if sub:
            self.pending = (text, (self.note,) if self.note else ())
        elif self.pending is not None and not self.pending[1]:
            # Two notes in a row: the second refines the first.
            self.note = f"{self.pending[0]} / {text}"
            self.pending = (self.note, ())
        else:
            self.note = text
            self.pending = (text, ())

    def article(
        self, numbers: tuple[str, ...], runs: list[tuple[str, bool, bool]]
    ) -> None:
        heading, notes = self.pending or ("", ())
        self.pending = None
        self.current = _Article(
            numbers=numbers,
            heading=heading,
            notes=notes,
            section_path=tuple(text for _, text in self.path),
        )
        self.articles.append(self.current)
        self.paragraph(runs)

    def paragraph(self, runs: list[tuple[str, bool, bool]]) -> None:
        if self.current is None:
            return
        number, text = _opening(runs)
        if number or text or not self.current.paragraphs:
            self.current.paragraphs.append(_Paragraph(number, text))

    def item(self, text: str, *, nested: bool) -> None:
        if self.current is None:
            return
        label, body = _item(text)
        if not body or _repealed(body):
            return
        if not self.current.paragraphs:
            self.current.paragraphs.append(_Paragraph("", ""))
        letters = self.current.paragraphs[-1].letters
        if nested and letters:
            parent_label, parent = letters[-1]
            letters[-1] = (
                parent_label,
                f"{parent} {render_item(label, body)}",
            )
        else:
            letters.append((label, body))

    def close(self) -> None:
        self.current = None


def _block_kind(block: _Block) -> str:
    style = block.style
    if block.frame:
        return "note"
    if style in _LEVELS or style in _NAMES:
        return "heading"
    if style == _NOTE:
        return "note"
    if style == _SUB_NOTE:
        return "sub_note"
    if (
        style.startswith(("xcitation", "xretraitcitation"))
        or style in _SKIPPED
    ):
        return "skip"
    if style.startswith("xretrait"):
        return (
            "nested"
            if style.startswith(("xretrait2", "xretrait3"))
            else "item"
        )
    if style == "xligneblanche":
        return "blank"
    return "text"


def _version_date(text: str) -> str:
    match = _EDITION_RE.search(text)
    if match is None:
        return ""
    month = _MONTHS.get(match.group("month").casefold())
    if month is None:
        return ""
    return f"{match.group('year')}-{month:02d}-{int(match.group('day')):02d}"


def _abbreviation(title: str) -> str:
    """The abbreviation in parentheses closing a title (``LPA``,
    ``Cst. NE``, ``LI-CC``); ``""`` for a short title in words."""
    found = _ABBREVIATION_RE.findall(title)
    if not found:
        return ""
    value = found[-1].strip()
    for token in value.split():
        if len(token) > 4 and sum(char.isupper() for char in token) < 2:
            return ""
    return value if any(char.isupper() for char in value) else ""


def _adoption_date(blocks: list[_Block]) -> str:
    """« 18 mars 2025 »: the ``xDateAdoption`` lines of the header and the
    lines after them in its cell (a year left in another style)."""
    parts: list[str] = []
    for block in blocks:
        if block.style == "xdateadoption":
            parts.append(block.text)
        elif parts:
            if not block.in_table or not block.text or block.frame:
                break
            if block.style != "msonormal" or len(block.text) > 12:
                break
            parts.append(block.text)
    return _clean(" ".join(parts))


def parse_rsn_act(
    page: str, number: str, *, title: str = ""
) -> CantonalActImport:
    """Read one act page of the RSN (French only).

    ``title`` is the act's title in the systematic table, which carries
    the adoption date; without it the page's title is used, followed by
    the adoption date. An article whose paragraphs are all repealed, and
    every article of a repealed group (« Art. 42 à Art. 48 »), is left out
    and listed in ``repealed``.

    Raises
    ------
    CantonalParseError
        When the page is not an act page of the RSN.
    CantonalNoArticle
        When the act has no article.
    """
    reader = _ActPage()
    reader.feed(page or "")
    reader.close()
    blocks = reader.blocks
    name = next((b.text for b in blocks if b.style == "xnom"), "")
    if not name:
        raise CantonalParseError(f"NE {number}: not an RSN act page")
    edition = next((b.text for b in blocks if b.style == "xedition"), "")
    adopted = _adoption_date(blocks)
    walker = _Reader()
    for block in blocks:
        if block.style == "row":
            # A table row inside an article (a tariff): one item, its
            # cells joined (« a) mise à ban | 300 francs »).
            cells = [cell for cell in block.cells if cell]
            if cells:
                walker.item(" | ".join(cells), nested=False)
            continue
        kind = _block_kind(block)
        text = block.text
        if block.in_table and not block.frame:
            continue
        if kind == "text" and _TOC_RE.match(text):
            break
        if kind == "heading":
            if text:
                walker.heading(block.style, text)
        elif kind in ("note", "sub_note"):
            if text:
                walker.marginal(text, sub=kind == "sub_note")
        elif kind == "blank":
            walker.close()
        elif kind == "skip":
            continue
        elif kind in ("item", "nested"):
            if text:
                walker.item(text, nested=kind == "nested")
        else:
            numbers, runs = _label(block)
            if numbers:
                walker.article(numbers, runs)
            elif not text:
                walker.close()
            else:
                walker.paragraph(block.runs)
    articles: list[ParsedArticle] = []
    repealed: dict[str, None] = {}
    for found in walker.articles:
        paragraphs = tuple(
            StatuteParagraph(
                number=paragraph.number,
                text="" if _repealed(paragraph.text) else paragraph.text,
                letters=tuple(paragraph.letters),
            )
            for paragraph in found.paragraphs
            if paragraph.letters or not _repealed(paragraph.text)
        )
        if not paragraphs or len(found.numbers) > 1:
            repealed.update(dict.fromkeys(found.numbers))
            continue
        articles.append(
            ParsedArticle(
                article=found.numbers[0],
                eid="",
                heading="" if _repealed(found.heading) else found.heading,
                paragraphs=paragraphs,
                section_path=found.section_path,
                notes=found.notes,
            )
        )
    unique = unique_articles(articles)
    if not unique:
        raise CantonalNoArticle(f"NE {number}: no article")
    full_title = title.strip() or (
        f"{name}, du {_clean(adopted)}" if adopted.strip() else name
    )
    return CantonalActImport(
        act=CantonalAct(
            canton=_CANTON,
            number=number,
            titles=(("fr", full_title),),
            abbreviations=(
                ("fr", _abbreviation(full_title) or _abbreviation(name)),
            ),
            page=rsn_page(number),
        ),
        version_date=_version_date(edition),
        valid_until="",
        articles=(("fr", unique),),
        repealed=tuple(
            number
            for number in repealed
            if number not in {article.article for article in unique}
        ),
    )


def rsn_page(number: str) -> str:
    """The act's page on rsn.ne.ch."""
    return f"{_BOOK}/htm/{quote(number, safe='.')}.htm"


class RsnSource:
    """The acts of Neuchâtel's systematic collection
    (:class:`lr_fedlex.CantonalSource`), read with ``client`` (which must
    allow :data:`RSN_HOST`)."""

    def __init__(self, client: CantonalClient) -> None:
        self.client = client

    @staticmethod
    def _check(canton: str) -> None:
        if canton != _CANTON:
            raise CantonalSourceError(
                f"the RSN publishes NE only, not {canton}"
            )

    def fetch_index(self, canton: str) -> tuple[CantonalListing, ...]:
        """The acts in force of Neuchâtel."""
        self._check(canton)
        return parse_rsn_listing(
            self.client.get_text(RSN_INDEX_URL, encoding=RSN_ENCODING)
        )

    def fetch_act(
        self, canton: str, entry: CantonalListing
    ) -> CantonalActImport:
        """One act of Neuchâtel (its page), read."""
        self._check(canton)
        return parse_rsn_act(
            self.client.get_text(
                rsn_page(entry.number), encoding=RSN_ENCODING
            ),
            entry.number,
            title=entry.title,
        )
