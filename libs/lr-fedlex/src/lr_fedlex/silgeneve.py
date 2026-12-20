"""Download and parse Geneva acts from silgeneve.ch.

silgeneve.ch, the canton's official legislation site, publishes no
structured format (no XML, JSON or Akoma Ntoso; its data folder cannot be
listed): each act in force is one HTML page exported from Word, in
windows-1252, at ``https://silgeneve.ch/legis/data/rsg_<slug>.htm``
(:func:`lr_fedlex.rsge_url`). The page's Word styles carry its structure,
which :func:`parse_silgeneve_act` reads (checked on the acts of
:data:`lr_fedlex.GENEVA_ACTS`):

* the header: « Dernières modifications au 26 janvier 2024 » (the date of
  the text in force; « Refonte » or nothing on a few acts), then a table
  holding the title with the abbreviation in parentheses (``TitreLoi``) and
  the rsGE number (``NoLoi``), the adoption date (``date``) and the entry
  into force (``vigueur``);
* headings ``partie``, ``titre``, ``chapitre`` (``chapitre0``) and
  ``section``, outermost first;
* an article's header ``article``: « Art. 10A  Heading », a footnote
  number in ``<sup>`` after the number (``Art. 3(19)``); a repealed article
  keeps its number only (``Art. 19(19)``), repealed groups are written
  ``[Art. 36A, 36B]``. A few headers carry another style (``sousmargi``,
  ``Texte``) and are recognised by their shape after a spacer;
* paragraphs ``Texte`` / ``TexteTL`` opening with their number in
  ``<sup>`` (``1``, ``3bis``); a paragraph holding its number and a
  footnote only is repealed;
* list items ``retrait1`` (« a) », « 1. », « 1° », « - »), nested items
  ``retrait2`` / ``retrait3``, which are written into their item's text;
* sub-notes inside an article (``sousnote``, ``sousmargi``, and
  ``article`` paragraphs that are no header: « I. Principe »), kept as
  unnumbered paragraphs;
* tables inside an article (tariffs, tax brackets): a row whose first cell
  is a label (« a) ») becomes that item, any other row an unlabelled item
  of its cells joined by « | »;
* the history of the act at the end (``Tteteintit``, ``Tadopt``,
  ``Tvigueur``), and anything after a rule (``ligne``) following the
  articles (an extract of an amending act's transitional provisions), are
  not articles.

Footnote calls (``(19)`` in ``<sup>``) are dropped from the text.
"""

from __future__ import annotations

import datetime as dt
import html
import logging
import re
import time

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Callable
from urllib.parse import urlparse

import requests

from lr_contracts import StatuteParagraph

from .articles import LATIN_SUFFIXES, normalize_article
from .geneva import (
    SILGENEVE_HOST,
    GenevaAct,
    GenevaCatalogue,
    geneva_article_document,
    geneva_catalogue,
    normalize_rsge_number,
    rsge_slug,
    rsge_url,
)
from .parser import ParsedAct, ParsedArticle, render_item

__all__ = [
    "SILGENEVE_TABLE_URL",
    "USER_AGENT",
    "GenevaActImport",
    "SilgeneveClient",
    "SilgeneveError",
    "SilgeneveNotFound",
    "SilgeneveParseError",
    "import_geneva_act",
    "parse_silgeneve_act",
    "rsge_table_acts",
    "rsge_table_numbers",
]

logger = logging.getLogger(__name__)

USER_AGENT = "literev-silgeneve/0.12 (statute index)"
#: The systematic table of the rsGE: every act in force, one link each.
SILGENEVE_TABLE_URL = (
    f"https://{SILGENEVE_HOST}/legis/program/books/rsg/toc.htm"
)
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class SilgeneveError(RuntimeError):
    """silgeneve.ch could not be reached or answered with an error."""


class SilgeneveNotFound(SilgeneveError):
    """silgeneve.ch has no page for this rsGE number (HTTP 404)."""


class SilgeneveParseError(ValueError):
    """The page is not a silgeneve act page, or holds no article."""


class SilgeneveNoArticle(SilgeneveParseError):
    """The act page holds no article: a treaty, an agreement or a historical
    act written as running text (rsGE A 1 01, the Act of Union of 1814;
    A 1 02, a treaty of 1749; K 1 22, a cross-border agreement)."""


# Client ----------------------------------------------------------------------


class SilgeneveClient:
    """Polite, sequential client of silgeneve.ch.

    Parameters
    ----------
    session
        ``requests`` session to use (one is created when omitted).
    timeout
        Seconds to wait for an answer.
    retries
        Attempts per page; network errors, 429 and 5xx answers are retried.
    backoff
        Seconds before the first retry; doubled after each attempt.
    delay
        Seconds between two requests, so an import never loads the site.
    sleep, clock
        Sleep and monotonic clock, replaceable in tests.
    """

    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        timeout: float = 60.0,
        retries: int = 3,
        backoff: float = 5.0,
        delay: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.session = session or requests.Session()
        self.timeout = timeout
        self.retries = max(1, retries)
        self.backoff = backoff
        self.delay = max(0.0, delay)
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None

    def _wait_turn(self) -> None:
        if self._last is not None:
            remaining = self.delay - (self._clock() - self._last)
            if remaining > 0:
                self._sleep(remaining)
        self._last = self._clock()

    def get(self, url: str) -> bytes:
        """Download one page of silgeneve.ch (``https`` only)."""
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != SILGENEVE_HOST:
            raise SilgeneveError(f"not a silgeneve.ch URL: {url}")
        delay = self.backoff
        last_error = ""
        for attempt in range(1, self.retries + 1):
            self._wait_turn()
            try:
                response = self.session.get(
                    url,
                    headers={"User-Agent": USER_AGENT},
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    if not response.content:
                        raise SilgeneveError(f"empty page: {url}")
                    return response.content
                if response.status_code == 404:
                    raise SilgeneveNotFound(f"no page at {url}")
                last_error = f"HTTP {response.status_code}"
                if response.status_code not in _RETRY_STATUSES:
                    break
            if attempt < self.retries:
                logger.warning(
                    "silgeneve request failed (%s), retrying in %.0fs: %s",
                    last_error,
                    delay,
                    url,
                )
                self._sleep(delay)
                delay *= 2
        raise SilgeneveError(f"GET {url} failed: {last_error}")

    def fetch_act(self, number: str) -> bytes:
        """The page of the act with rsGE number ``number``."""
        return self.get(rsge_url(number))

    def fetch_table(self) -> bytes:
        """The systematic table of the rsGE (:data:`SILGENEVE_TABLE_URL`)."""
        return self.get(SILGENEVE_TABLE_URL)


_TABLE_ROW_RE = re.compile(r"<tr[\s>].*?</tr>", re.I | re.S)
_TABLE_LINK_RE = re.compile(
    r"""href=["'][^"']*?rsg_([a-z]\d_\w+?)\.htm""", re.I
)
_TABLE_CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_TITLE_ABBREVIATION_RE = re.compile(r"\s*\(([^()]{1,30})\)\s*$")


def _slug_number(slug: str) -> str | None:
    """The rsGE number of a page name, when it gives the page back."""
    letter, rest = slug[:2], slug[3:]
    number = normalize_rsge_number(
        f"{letter[0]} {letter[1]} {rest.replace('p', '.')}"
    )
    if number is None or rsge_slug(number) != slug.lower():
        return None
    return number


def rsge_table_acts(document: bytes | str) -> list[GenevaAct]:
    """Every act of the systematic table of the rsGE, in its order.

    A row links to the act's page (``htm/rsg_e3_10.htm``, see
    :func:`lr_fedlex.geneva.rsge_slug`) and gives its title, ending with
    its abbreviation in brackets (« Loi sur le Tribunal des prud'hommes
    (LTPH) »). A page name that no rsGE number gives back (``a1_11p0``, a
    law authorising an accession to a concordat) is left out: the import
    fetches an act by its number.
    """
    acts: dict[str, GenevaAct] = {}
    for row in _TABLE_ROW_RE.findall(_decode(document)):
        link = _TABLE_LINK_RE.search(row)
        number = _slug_number(link.group(1)) if link else None
        if number is None or number in acts:
            continue
        cells = [
            _clean(html.unescape(_TAG_RE.sub(" ", cell)))
            for cell in _TABLE_CELL_RE.findall(row)
        ]
        title = next(
            (cell for cell in cells[1:] if cell and cell != number), ""
        )
        found = _TITLE_ABBREVIATION_RE.search(title)
        abbreviation = found.group(1).strip() if found else ""
        if found:
            title = title[: found.start()].strip()
        acts[number] = GenevaAct(number, abbreviation, title)
    return list(acts.values())


def rsge_table_numbers(document: bytes | str) -> list[str]:
    """The rsGE numbers of :func:`rsge_table_acts`, in the table's order."""
    return [act.number for act in rsge_table_acts(document)]


# HTML blocks -----------------------------------------------------------------


@dataclass(slots=True)
class _Block:
    """A paragraph of the page (``cells`` empty), or a table row."""

    cls: str
    text: str = ""
    number: str = ""
    cells: list[tuple[frozenset[str], str]] = field(default_factory=list)

    @property
    def is_row(self) -> bool:
        return bool(self.cells)

    @property
    def classes(self) -> frozenset[str]:
        if not self.cells:
            return frozenset({self.cls})
        return frozenset().union(*(classes for classes, _ in self.cells))


_SPACE_RE = re.compile(r"[\s\u00a0\u202f]+")
_LATIN = "|".join(sorted(LATIN_SUFFIXES, key=len, reverse=True))
# A footnote call in <sup>: "(19)", "(a)", or a piece of one ("(43", ")").
_FOOTNOTE_RE = re.compile(r"[(\s]*\d{0,4}[a-z]?[)\s]*")
_PARAGRAPH_NUMBER_RE = re.compile(rf"\d{{1,3}}(?:[a-z]|{_LATIN})?")
_TRANSLATE = str.maketrans(
    {"\u2011": "-", "\u2010": "-", "\u00ad": "", "\u2019": "'"}
)


def _clean(text: str) -> str:
    return _SPACE_RE.sub(" ", text.translate(_TRANSLATE)).strip()


class _PageParser(HTMLParser):
    """Turn a silgeneve page into paragraph and table-row blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[_Block] = []
        self.title = ""
        self._in_title = False
        self._in_body = False
        self._block: _Block | None = None
        self._parts: list[str] = []
        self._sup_depth = 0
        self._sup: list[str] = []
        self._rows: list[list[tuple[frozenset[str], str]]] = []
        self._cell: list[tuple[str, str]] | None = None
        self._cells_stack: list[list[tuple[str, str]] | None] = []
        self._skip = 0

    # Elements ---------------------------------------------------------------

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag == "title":
            self._in_title = True
        elif tag == "body":
            self._in_body = True
        elif tag in ("script", "style"):
            self._skip += 1
        if not self._in_body:
            return
        if tag == "p" or tag in ("h1", "h2", "h3", "h4", "h5", "h6", "li"):
            self._end_block()
            cls = next((v or "" for k, v in attrs if k == "class"), "")
            self._block = _Block(cls=cls or tag)
            self._parts = []
        elif tag == "br":
            self._append(" ")
        elif tag == "sup":
            if self._sup_depth == 0:
                self._sup = []
            self._sup_depth += 1
        elif tag == "tr":
            self._rows.append([])
        elif tag in ("td", "th"):
            self._end_block()
            self._cells_stack.append(self._cell)
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        if not self._in_body:
            return
        if tag == "p" or tag in ("h1", "h2", "h3", "h4", "h5", "h6", "li"):
            self._end_block()
        elif tag == "sup" and self._sup_depth:
            self._sup_depth -= 1
            if self._sup_depth == 0:
                self._end_sup()
        elif tag in ("td", "th"):
            self._end_block()
            cell = self._cell or []
            self._cell = self._cells_stack.pop() if self._cells_stack else None
            if self._rows:
                classes = frozenset(cls for cls, _ in cell)
                text = _clean(" ".join(text for _, text in cell))
                self._rows[-1].append((classes, text))
        elif tag == "tr" and self._rows:
            cells = self._rows.pop()
            if any(text for _, text in cells) or any(c for c, _ in cells):
                self.blocks.append(_Block(cls="", cells=cells))
        elif tag == "body":
            self._end_block()
            self._in_body = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return
        if self._skip or not self._in_body:
            return
        if self._sup_depth:
            self._sup.append(data)
        else:
            self._append(data)

    # Helpers ----------------------------------------------------------------

    def _append(self, text: str) -> None:
        if self._block is not None:
            self._parts.append(text)

    def _end_sup(self) -> None:
        raw = _clean("".join(self._sup))
        self._sup = []
        if self._block is None or not raw:
            return
        if _FOOTNOTE_RE.fullmatch(raw) and ("(" in raw or ")" in raw):
            return
        written = _clean("".join(self._parts))
        if (
            not written
            and not self._block.number
            and _PARAGRAPH_NUMBER_RE.fullmatch(raw)
        ):
            self._block.number = raw
            return
        # "1<sup>er</sup>", "m<sup>2</sup>": part of the text.
        self._parts.append(raw)

    def _end_block(self) -> None:
        block = self._block
        if block is None:
            return
        if self._sup_depth:
            self._sup_depth = 0
            self._end_sup()
        block.text = _clean("".join(self._parts))
        self._block = None
        self._parts = []
        if self._cell is not None:
            text = block.text
            if block.number:
                text = f"{block.number} {text}".strip()
            self._cell.append((block.cls, text))
        else:
            self.blocks.append(block)


def _decode(document: bytes | str) -> str:
    if isinstance(document, str):
        return document
    head = document[:2048].decode("ascii", errors="ignore").lower()
    charset = re.search(r"charset=[\"']?([a-z0-9_-]+)", head)
    encoding = charset.group(1) if charset else "windows-1252"
    try:
        return document.decode(encoding, errors="replace")
    except LookupError:
        return document.decode("windows-1252", errors="replace")


def _blocks(document: bytes | str) -> tuple[list[_Block], str]:
    parser = _PageParser()
    parser.feed(_decode(document))
    parser.close()
    return parser.blocks, _clean(parser.title)


# Dates -----------------------------------------------------------------------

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
_FRENCH_DATE_RE = re.compile(
    r"(?P<day>\d{1,2})\s*(?:er)?\s+(?P<month>[a-zéû]+)\s+(?P<year>\d{4})",
    re.IGNORECASE,
)
_DOTTED_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
_MODIFIED_RE = re.compile(r"derni[èe]res?\s+modifications?\s+au\s+(.*)", re.I)
_IN_FORCE_RE = re.compile(r"entr[ée]e\s+en\s+vigueur\s*:?\s*(.*)", re.I)


def _french_date(text: str) -> str:
    match = _FRENCH_DATE_RE.search(text or "")
    if match is None:
        return ""
    month = _MONTHS.get(match.group("month").casefold())
    if month is None:
        return ""
    try:
        return dt.date(
            int(match.group("year")), month, int(match.group("day"))
        ).isoformat()
    except ValueError:
        return ""


def _dotted_date(text: str) -> str:
    match = _DOTTED_DATE_RE.search(text or "")
    if match is None:
        return ""
    day, month, year = (int(part) for part in match.groups())
    try:
        return dt.date(year, month, day).isoformat()
    except ValueError:
        return ""


# Structure -------------------------------------------------------------------

_HEADING_LEVELS = {
    "partie": 0,
    "titre": 1,
    "chapitre": 2,
    "chapitre0": 2,
    "section": 3,
}
# Level of a heading typed as text, below the last styled heading.
_SUBHEADING = 4
_HISTORY_CLASSES = frozenset(
    {
        "Tteteintit",
        "Tteteadopt",
        "Ttetevigueur",
        "TIntit",
        "Ttexte",
        "Tadopt",
        "Tvigueur",
        "Tmodifi",
        "TMemo",
        "Tentete",
    }
)
_HEADER_CLASSES = frozenset(
    {"TitreLoi", "NoLoi", "date", "vigueur", "GC", "Vu", "retour1", "retour2"}
)
_SPACERS = frozenset({"retour1", "retour2"})
_SUBNOTES = frozenset({"sousnote", "sousmargi"})
_NESTED_ITEMS = frozenset({"retrait2", "retrait3"})
_NUM = rf"\d{{1,4}}(?:[A-Z]{{1,2}}|[a-z](?![a-zà-ÿ]))?(?:{_LATIN})?"
_HEADER_RE = re.compile(
    rf"^Art\.?\s*(?P<num>{_NUM})(?![\wÀ-ÿ])\s*(?P<heading>.*)$"
)
# The one article of a single-article act (rsGE L 5 15: « Article unique »).
_UNIQUE_RE = re.compile(r"^Article\s+unique\b\.?\s*(?P<heading>.*)$", re.I)
UNIQUE_ARTICLE = "unique"
_REPEALED_GROUP_RE = re.compile(r"^\[\s*Art\.?")
_GROUP_NUMBER_RE = re.compile(rf"(?<![\w])(?:{_NUM})(?![\wÀ-ÿ])")
_ABBREVIATION_RE = re.compile(r"\((?P<abbreviation>[^()]{1,40})\)\s*$")
# List labels: "a)", "wa)", "A)", "1.", "1°", "I.", a hyphen, an en dash or a bullet.
_LABEL_RE = re.compile(
    r"^(?:(?P<letter>[a-zA-Z]{1,2})\)|(?P<degree>\d{1,3}°)|"
    r"(?P<number>\d{1,3}|[IVX]{1,4})\.|(?P<dash>[-\u2013\u2022]))"
    r"(?:\s+|$)(?P<text>.*)$",
    re.DOTALL,
)


def _label(text: str) -> tuple[str, str]:
    """``("a", "text")`` for « a) text »; ``("", text)`` without a label."""
    match = _LABEL_RE.match(text)
    if match is None:
        return "", text
    label = (
        match.group("letter")
        or match.group("degree")
        or match.group("number")
        or match.group("dash")
    )
    if match.group("letter"):
        label = label.lower()
    return label, match.group("text").strip()


@dataclass(slots=True)
class _Paragraph:
    number: str
    text: str
    letters: list[tuple[str, str]] = field(default_factory=list)

    def frozen(self) -> StatuteParagraph:
        return StatuteParagraph(
            number=self.number, text=self.text, letters=tuple(self.letters)
        )


@dataclass(slots=True)
class _Article:
    number: str
    heading: str
    section_path: tuple[str, ...]
    paragraphs: list[_Paragraph] = field(default_factory=list)

    def current(self) -> _Paragraph:
        if not self.paragraphs:
            self.paragraphs.append(_Paragraph("", ""))
        return self.paragraphs[-1]

    @property
    def empty(self) -> bool:
        return not any(
            paragraph.text or paragraph.letters
            for paragraph in self.paragraphs
        )


@dataclass(slots=True)
class _Header:
    number: str = ""
    title: str = ""
    abbreviation: str = ""
    modified: str = ""
    in_force: str = ""
    history: list[str] = field(default_factory=list)


class _Builder:
    """Walk the blocks of an act page into articles."""

    def __init__(self) -> None:
        self.header = _Header()
        self.articles: list[ParsedArticle] = []
        self.repealed: list[str] = []
        self.skipped: list[str] = []
        self._path: list[str] = ["", "", "", "", ""]
        self._article: _Article | None = None
        self._seen: set[str] = set()
        self._group: list[str] | None = None
        self._previous = ""

    def run(self, blocks: list[_Block]) -> None:
        position = 0
        ended = False
        for position, block in enumerate(blocks):
            if block.classes & _HISTORY_CLASSES:
                ended = True
                break
            if block.cls == "ligne" and (self.articles or self._article):
                ended = True
                break
            self._block(block)
            self._previous = (
                block.cls if block.text or block.is_row else "spacer"
            )
        self._finish()
        if ended:
            rest = blocks[position:]
            self._read_history(rest)
            if rest and not (rest[0].classes & _HISTORY_CLASSES):
                self.skipped.append("text after the act's last rule")

    # Header and history -----------------------------------------------------

    def _read_header(self, block: _Block) -> bool:
        """Read a header block; whether it was one."""
        if block.is_row:
            found = False
            for classes, text in block.cells:
                if "TitreLoi" in classes:
                    self.title(text)
                    found = True
                if "NoLoi" in classes:
                    self.header.number = normalize_rsge_number(text) or ""
                    found = True
            return found
        if block.cls == "TitreLoi":
            self.title(block.text)
            return True
        if block.cls == "NoLoi":
            self.header.number = normalize_rsge_number(block.text) or ""
            return True
        modified = _MODIFIED_RE.search(block.text)
        if modified is not None and not self.header.modified:
            self.header.modified = _french_date(modified.group(1))
            return True
        if block.cls == "vigueur" or (
            block.cls not in ("Texte", "TexteTL")
            and _IN_FORCE_RE.search(block.text)
            and not self.header.in_force
        ):
            found_date = _IN_FORCE_RE.search(block.text)
            if found_date is not None and not self.header.in_force:
                self.header.in_force = _french_date(found_date.group(1))
            return True
        return block.cls in _HEADER_CLASSES

    def title(self, text: str) -> None:
        abbreviation = _ABBREVIATION_RE.search(text)
        if abbreviation is not None:
            self.header.abbreviation = abbreviation.group(
                "abbreviation"
            ).strip()
            text = text[: abbreviation.start()]
        self.header.title = _clean(text)

    def _read_history(self, blocks: list[_Block]) -> None:
        for block in blocks:
            for classes, text in block.cells:
                if "Tvigueur" in classes:
                    date = _dotted_date(text)
                    if date:
                        self.header.history.append(date)

    # Body -------------------------------------------------------------------

    def _block(self, block: _Block) -> None:
        if self._group is not None:
            self._continue_group(block)
            return
        if self._article is None and not self.articles:
            if self._read_header(block):
                return
        if block.is_row:
            self._row(block)
            return
        level = _HEADING_LEVELS.get(block.cls)
        if level is not None:
            self._finish()
            self._path[level] = block.text
            for deeper in range(level + 1, len(self._path)):
                self._path[deeper] = ""
            return
        if block.cls == "article":
            self._article_block(block)
            return
        if not block.text and not block.number:
            return
        if block.cls in _SPACERS or block.cls in ("GC", "Vu", "ligne"):
            return
        header = _HEADER_RE.match(block.text)
        if (
            header is not None
            and not block.number
            and self._previous in ("spacer", *_SPACERS)
            and len(header.group("heading")) <= 120
            and not header.group("heading").rstrip().endswith((".", ":", ";"))
        ):
            # A header typed in another style (« Art. 43 Contenu »).
            self._start(header.group("num"), header.group("heading"))
            return
        if self._article is None:
            if self.articles or any(self._path):
                # « 1. Vente de biens immeubles » under « § 4 Ventes »: a
                # heading typed as text, above the next articles.
                self._path[_SUBHEADING] = block.text
            return
        if block.cls in _SUBNOTES:
            self._article.paragraphs.append(_Paragraph("", block.text))
            return
        if block.number:
            if block.text:
                self._article.paragraphs.append(
                    _Paragraph(block.number, block.text)
                )
            return
        if block.cls.startswith("retrait"):
            self._item(block)
            return
        self._article.paragraphs.append(_Paragraph("", block.text))

    def _article_block(self, block: _Block) -> None:
        text = block.text
        if not text:
            return
        if _REPEALED_GROUP_RE.match(text):
            self._finish()
            self._group = [text]
            if "]" in text:
                self._end_group()
            return
        header = _HEADER_RE.match(text)
        if header is not None:
            self._start(header.group("num"), header.group("heading"))
            return
        unique = _UNIQUE_RE.match(text)
        if unique is not None and not self.articles and self._article is None:
            self._start(UNIQUE_ARTICLE, unique.group("heading"))
            return
        if self._article is not None:
            # « I. Principe », « Dissolution »: a note inside the article.
            self._article.paragraphs.append(_Paragraph("", text))
        else:
            self.skipped.append(text[:60])

    def _continue_group(self, block: _Block) -> None:
        if self._group is None:
            return
        self._group.append(block.text)
        if "]" in block.text or block.cls != "article":
            self._end_group()

    def _end_group(self) -> None:
        text = " ".join(self._group or ())
        self._group = None
        for number in _GROUP_NUMBER_RE.findall(text.split("]")[0]):
            designation = normalize_article(number)
            if designation and designation not in self.repealed:
                self.repealed.append(designation)

    def _start(self, number: str, heading: str) -> None:
        self._finish()
        self._article = _Article(
            number=number,
            heading=_clean(heading),
            section_path=tuple(part for part in self._path if part),
        )

    def _item(self, block: _Block) -> None:
        assert self._article is not None
        label, text = _label(block.text)
        if not text:
            # « b) (12) »: a repealed item.
            return
        paragraph = self._article.current()
        if block.cls in _NESTED_ITEMS and paragraph.letters:
            code, previous = paragraph.letters[-1]
            nested = render_item(label, text)
            paragraph.letters[-1] = (code, f"{previous} {nested}".strip())
            return
        paragraph.letters.append((label, text))

    def _row(self, block: _Block) -> None:
        if self._article is None:
            return
        cells = [text for _, text in block.cells if text]
        if not cells:
            return
        label, first = _label(cells[0])
        paragraph = self._article.current()
        if label and not first:
            text = " ".join(cells[1:])
            if text:
                paragraph.letters.append((label, text))
            return
        paragraph.letters.append(("", " | ".join(cells)))

    def _finish(self) -> None:
        article = self._article
        self._article = None
        if article is None:
            return
        designation = (
            UNIQUE_ARTICLE
            if article.number == UNIQUE_ARTICLE
            else normalize_article(article.number)
        )
        if not designation:
            self.skipped.append(f"Art. {article.number}")
            return
        if article.empty:
            if designation not in self.repealed:
                self.repealed.append(designation)
            return
        if designation in self._seen:
            self.skipped.append(f"Art. {article.number} (twice)")
            return
        self._seen.add(designation)
        paragraphs = tuple(
            paragraph.frozen()
            for paragraph in article.paragraphs
            if paragraph.text or paragraph.letters
        )
        self.articles.append(
            ParsedArticle(
                article=designation,
                eid="",
                heading=article.heading,
                paragraphs=paragraphs,
                section_path=article.section_path,
            )
        )


def parse_silgeneve_act(document: bytes | str) -> ParsedAct:
    """Split a silgeneve act page into articles.

    Parameters
    ----------
    document
        The page, as downloaded (bytes, in the charset its ``<meta>``
        names) or decoded.

    Returns
    -------
    ParsedAct
        ``sr`` is the rsGE number, ``lang`` ``fr``, ``version_date`` the
        date of the text in force (« Dernières modifications au … »; else
        the latest entry into force of the act's history, or its own),
        ``title`` and ``abbreviation`` as the page writes them. Repealed
        articles are listed in ``repealed``, text that is no article in
        ``skipped``.

    Raises
    ------
    SilgeneveParseError
        When the page has no rsGE number, no title or no article.
    """
    blocks, page_title = _blocks(document)
    builder = _Builder()
    builder.run(blocks)
    header = builder.header
    number = header.number
    # "rsGE E 4 10: Loi ... (LaCP)" in <title>, when the header lacks them.
    prefix, _, rest = page_title.partition(":")
    if not number:
        number = normalize_rsge_number(prefix) or ""
    if not header.title and rest.strip():
        builder.title(rest)
    if not number or not header.title:
        raise SilgeneveParseError("not a silgeneve act page")
    if not builder.articles:
        raise SilgeneveNoArticle(f"rsGE {number}: no article found")
    version_date = header.modified or max(
        [header.in_force, *header.history], default=""
    )
    return ParsedAct(
        sr=number,
        lang="fr",
        version_date=version_date,
        title=header.title,
        abbreviation=header.abbreviation,
        articles=tuple(builder.articles),
        repealed=tuple(builder.repealed),
        skipped=tuple(builder.skipped),
    )


# Import ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GenevaActImport:
    """One Geneva act downloaded, parsed and turned into index documents.

    ``act`` holds the title and abbreviation the page gives, with the
    aliases of the catalogue entry.
    """

    act: GenevaAct
    parsed: ParsedAct
    documents: tuple[dict[str, Any], ...]

    @property
    def version_date(self) -> str:
        return self.parsed.version_date


def import_geneva_act(
    client: SilgeneveClient,
    number: str,
    *,
    catalogue: GenevaCatalogue | None = None,
) -> GenevaActImport:
    """Download, parse and build the index documents of one Geneva act.

    Raises
    ------
    ValueError
        When ``number`` is not an rsGE number.
    SilgeneveError
        When the page cannot be downloaded (:class:`SilgeneveNotFound` for
        a number silgeneve does not know).
    SilgeneveParseError
        When the page cannot be read, or is another act's.
    """
    canonical = normalize_rsge_number(number)
    if canonical is None:
        raise ValueError(f"not an rsGE number: {number!r}")
    parsed = parse_silgeneve_act(client.fetch_act(canonical))
    if parsed.sr != canonical:
        raise SilgeneveParseError(
            f"rsGE {canonical}: the page is the act {parsed.sr}"
        )
    entry = (catalogue or geneva_catalogue()).by_number(canonical)
    act = GenevaAct(
        number=canonical,
        abbreviation=parsed.abbreviation
        or (entry.abbreviation if entry else ""),
        title=parsed.title,
        aliases=tuple(
            alias
            for alias in (*(entry.all_abbreviations if entry else ()),)
            if alias != parsed.abbreviation
        ),
    )
    count = len(parsed.articles)
    documents = tuple(
        geneva_article_document(
            act,
            article,
            version_date=parsed.version_date,
            version_articles=count,
        )
        for article in parsed.articles
    )
    return GenevaActImport(act=act, parsed=parsed, documents=documents)
