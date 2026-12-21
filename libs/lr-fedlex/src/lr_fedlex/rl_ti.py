"""Cantonal law of Ticino: the Raccolta delle leggi (RL) on www3.ti.ch.

The canton publishes its systematic collection, in Italian only, on
``www3.ti.ch`` (:data:`RL_HOST`) as HTML pages, without a structured format:

* the listing ``/CAN/RLeggi/public/index.php/raccolta-leggi/elenco-atti``,
  nested lists with one link per act in force, « 705.210  Regolamento sulla
  protezione antincendio (RPA) - 6 dicembre 2023 », to
  ``.../legge-piatta/num/<id>`` (:func:`parse_rl_listing`; the id is the
  listing's ``key``);
* the act ``.../legge-piatta/num/<id>``: its number in ``<h2>``, then the
  text exported from Word by Aspose.Words, styled ``<p><span>`` paragraphs
  whose styles carry the structure (:func:`parse_rl_act`):

  - the header, centred: the title in bold (« Regolamento » / « sulla
    protezione antincendio » / « (RPA) »), then « del 6 dicembre 2023
    (stato 18 dicembre 2026) », the date of the text in force after
    « stato »;
  - the structure, centred: « Capitolo primo », « TITOLO I » followed by
    its bold title, and bold sub-headings (« A. Norme comuni »);
  - an article's heading, a bold paragraph before it, sometimes followed by
    the provision it applies (« (art. 1 LPA) »), dropped; several bold
    paragraphs make notes (« Comune » / « 1. garanzia »), a lettered or
    numbered note inheriting the topic of the article before;
  - the article, a bold « Art. 2 » (a superscript « bis » after it for
    « Art. 34bis »), the paragraph numbers in superscript spans
    (``vertical-align:2pt``), the items « a) » / « - » in paragraphs with a
    negative ``text-indent``; a repealed article, paragraph or item is
    « … », a repealed group « Art. 9-16 … »;
  - footnote calls (``<a href="#_ftn1">``) are dropped, the notes at the
    end (``<div id="_ftn1">``) and what follows an article after a blank
    paragraph (« Pubblicato nel BU », annexes) are not read.

The acts become :class:`lr_fedlex.CantonalActImport` (see
:mod:`lr_fedlex.cantonal`), read by :class:`RlSource`.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from html.parser import HTMLParser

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
    plain_text,
    unique_articles,
)
from .parser import ParsedArticle, render_item

__all__ = [
    "RL_HOST",
    "RlSource",
    "parse_rl_act",
    "parse_rl_listing",
    "rl_page",
]

#: The host of Ticino's Raccolta delle leggi.
RL_HOST = "www3.ti.ch"
_BASE = f"https://{RL_HOST}/CAN/RLeggi/public/index.php/raccolta-leggi"
_LISTING_URL = f"{_BASE}/elenco-atti"

_LISTING_LINK_RE = re.compile(
    r"<a\s[^>]*href=['\"][^'\"]*/legge-piatta/num/(?P<key>\d+)['\"][^>]*>"
    r"(?P<text>.*?)</a>",
    re.DOTALL | re.IGNORECASE,
)
_LISTING_TEXT_RE = re.compile(r"^(?P<number>\d+(?:\.\d+)*)\s+(?P<title>.*)$")
# « - 6 dicembre 2023 » (« -18 dicembre 1985 ») after the title.
_LISTING_DATE_RE = re.compile(r"\s*-\s*\d{1,2}°?\.?\s+[^\W\d]+\s+\d{4}\s*$")
_ABBREVIATION_RE = re.compile(r"\((?P<abbreviation>[^()]{1,60})\)\s*$")

_MONTHS = {
    name: index
    for index, name in enumerate(
        (
            "gennaio",
            "febbraio",
            "marzo",
            "aprile",
            "maggio",
            "giugno",
            "luglio",
            "agosto",
            "settembre",
            "ottobre",
            "novembre",
            "dicembre",
        ),
        start=1,
    )
}
_STATE_RE = re.compile(
    r"stato\s+(?:al\s+)?(?P<day>\d{1,2})\s*°?\s+(?P<month>[^\W\d]+)\s+"
    r"(?P<year>\d{4})",
    re.IGNORECASE,
)
_DATE_LINE_RE = re.compile(r"^\(?\s*del\s", re.IGNORECASE)
_LATIN = "|".join(sorted(LATIN_SUFFIXES, key=len, reverse=True))
_ARTICLE_RE = re.compile(
    rf"^art(?:icolo|\.)?\s*(?P<number>\d+\s*(?:{_LATIN}|[a-z])?)\s*\.?$",
    re.IGNORECASE,
)
_RANGE_RE = re.compile(
    r"^art\.?\s*(?P<first>\d+)(?P<first_letter>[a-z]?)\s*[-\u2013]\s*"
    r"(?P<last>\d+)(?P<last_letter>[a-z]?)\s*\.?$",
    re.IGNORECASE,
)
_SUFFIX_RE = re.compile(rf"^(?:{_LATIN}|[a-z])$")
# A paragraph number in superscript, sometimes with the first letter of the
# text inside it (« 4bisI » for « 4bis Il termine »).
_PARAGRAPH_NUMBER_RE = re.compile(
    rf"^(?P<number>\d+(?:{_LATIN}|[a-z](?![a-z]))?)(?P<rest>.*)$"
)
_STRUCTURE_RE = re.compile(
    r"^(?P<word>parte|libro|titolo|capitolo|sezione|sottosezione)\b",
    re.IGNORECASE,
)
_STRUCTURE_RANKS = {
    "parte": 0,
    "libro": 0,
    "titolo": 1,
    "capitolo": 2,
    "sezione": 3,
    "sottosezione": 4,
}
_LETTER_HEADING_RE = re.compile(r"^[A-Z]\.\s")
# A note under a topic: « 1. garanzia », « 1.1 autonomia », « a) forma ».
_SUBNOTE_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[a-z]{1,2}\)|[IVX]+\.)\s")
_LABEL_RE = re.compile(
    r"^(?:(?P<letter>[a-zA-Z]{1,2})\)|(?P<degree>\d{1,3}°)|"
    r"(?P<numbered>\d{1,3}[a-z]{1,2})\)|"
    r"(?P<number>\d{1,3}|[IVX]{1,4})\.|(?P<dash>[-\u2013\u2022]))"
    r"(?:\s+|$)(?P<text>.*)$",
    re.DOTALL,
)
_DASHES = frozenset({"-", "\u2013", "\u2022"})
_SUPERSCRIPT_RE = re.compile(r"vertical-align\s*:\s*(?:\d*\.)?\d+pt")
_BOLD_RE = re.compile(r"font-weight\s*:\s*(?:bold|[6-9]00)")
_INDENT_RE = re.compile(r"text-indent\s*:\s*-")
_CENTRED_RE = re.compile(r"text-align\s*:\s*center")
_SPACE_RE = re.compile(r"\s+")
_SKIPPED_TAGS = frozenset({"head", "script", "style", "title"})


@dataclass(slots=True)
class _Run:
    """A stretch of text of one kind: ``bold``, ``number`` (superscript) or
    ``text``."""

    kind: str
    text: str


@dataclass(slots=True)
class _Block:
    """One paragraph of the page, or one table row (``cells``)."""

    runs: list[_Run] = field(default_factory=list)
    centred: bool = False
    indented: bool = False
    cells: list[str] | None = None

    @property
    def text(self) -> str:
        return _clean("".join(run.text for run in self.runs))

    def add(self, kind: str, text: str, *, new: bool = False) -> None:
        if self.runs and self.runs[-1].kind == kind and not new:
            self.runs[-1].text += text
        else:
            self.runs.append(_Run(kind, text))

    def meaningful(self) -> list[_Run]:
        """The runs that hold more than spaces."""
        return [run for run in self.runs if _clean(run.text)]


def _clean(text: str) -> str:
    return _SPACE_RE.sub(" ", text.replace("\u00a0", " ")).strip()


class _PageParser(HTMLParser):
    """Collect an act page's number (``<h2>``) and its paragraphs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.number = ""
        self.blocks: list[_Block] = []
        self._skip = 0
        self._done = False
        self._in_h2 = False
        self._h2_text = ""
        self._block: _Block | None = None
        self._spans: list[str] = []
        self._bold_tags = 0
        self._note = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._new_span = False

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if self._done:
            return
        values = {name: value or "" for name, value in attrs}
        if values.get("id", "").startswith("_ftn"):
            # The footnotes, at the end of the text.
            self._finish_block()
            self._done = True
            return
        if tag in _SKIPPED_TAGS:
            self._skip += 1
        elif tag == "h2" and not self.number:
            self._in_h2 = True
        elif tag == "a":
            if values.get("href", "").startswith("#_ftn") or self._note:
                self._note += 1
        elif tag == "p":
            self._finish_block()
            style = values.get("style", "")
            self._block = _Block(
                centred=bool(_CENTRED_RE.search(style)),
                indented=bool(_INDENT_RE.search(style)),
            )
        elif tag == "span":
            style = values.get("style", "")
            self._spans.append(style)
            self._new_span = True
            if "inline-block" in style:
                # A tab stop between a number and its text.
                self._data(" ")
        elif tag in ("b", "strong"):
            self._bold_tags += 1
        elif tag == "br":
            self._data(" ")
        elif tag == "tr":
            self._finish_block()
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if self._done:
            return
        if tag in _SKIPPED_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag == "h2" and self._in_h2:
            self._in_h2 = False
            self.number = _clean(self._h2_text)
        elif tag == "a" and self._note:
            self._note -= 1
        elif tag == "p":
            self._finish_block()
        elif tag == "span" and self._spans:
            self._spans.pop()
        elif tag in ("b", "strong"):
            self._bold_tags = max(0, self._bold_tags - 1)
        elif tag in ("td", "th") and self._cell is not None:
            self._finish_block()
            if self._row is not None:
                self._row.append(_clean(" ".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self._finish_block()
            self.blocks.append(_Block(cells=self._row))
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._done or self._skip:
            return
        if self._in_h2:
            self._h2_text += data
            return
        if self._note:
            return
        self._data(data)

    def _data(self, data: str) -> None:
        if self._block is None:
            return
        innermost = self._spans[-1] if self._spans else ""
        if _SUPERSCRIPT_RE.search(innermost):
            kind = "number"
        elif self._bold_tags or any(_BOLD_RE.search(s) for s in self._spans):
            kind = "bold"
        else:
            kind = "text"
        # Each superscript span is a number of its own (« bis », then « 1 »).
        self._block.add(kind, data, new=kind == "number" and self._new_span)
        self._new_span = False

    def _finish_block(self) -> None:
        block = self._block
        self._block = None
        self._spans = []
        if block is None:
            return
        if self._cell is not None:
            self._cell.append(block.text)
        else:
            self.blocks.append(block)


def _blocks(document: str) -> tuple[str, list[_Block]]:
    parser = _PageParser()
    parser.feed(document)
    parser.close()
    parser._finish_block()
    return parser.number, parser.blocks


def _label(text: str) -> tuple[str, str]:
    """``("a", "text")`` for « a) text »; ``("", text)`` without a label."""
    match = _LABEL_RE.match(text)
    if match is None:
        return "", text
    label = (
        match.group("letter")
        or match.group("degree")
        or match.group("numbered")
        or match.group("number")
        or match.group("dash")
    )
    if match.group("letter"):
        label = label.lower()
    return label, match.group("text").strip()


def _label_kind(label: str) -> str:
    """``letter``, ``number``, ``dash`` or ``""`` (no label)."""
    if not label:
        return ""
    if label in _DASHES:
        return "dash"
    if label[0].isdigit() or re.fullmatch(r"[IVX]+", label):
        return "number"
    return "letter"


def _italian_date(text: str) -> str:
    """``2026-12-18`` for « stato 18 dicembre 2026 », else ``""``."""
    match = _STATE_RE.search(text)
    if match is None:
        return ""
    month = _MONTHS.get(match.group("month").casefold())
    if month is None:
        return ""
    return f"{match.group('year')}-{month:02d}-{int(match.group('day')):02d}"


def _expand_range(match: re.Match[str]) -> list[str]:
    """The articles of a repealed group « Art. 9-16 », « Art. 321a-321i »."""
    first, last = int(match.group("first")), int(match.group("last"))
    first_letter = match.group("first_letter").lower()
    last_letter = match.group("last_letter").lower()
    if first == last and last_letter:
        start = ord(first_letter) if first_letter else ord("a") - 1
        return [
            f"{first}{chr(code)}" if code >= ord("a") else str(first)
            for code in range(start, ord(last_letter) + 1)
        ]
    if not first_letter and not last_letter and 0 < last - first <= 200:
        return [str(number) for number in range(first, last + 1)]
    return [
        f"{match.group('first')}{first_letter}",
        f"{match.group('last')}{last_letter}",
    ]


@dataclass(slots=True)
class _Paragraph:
    number: str
    text: str
    letters: list[tuple[str, str]] = field(default_factory=list)
    top_kind: str = ""

    def frozen(self) -> StatuteParagraph | None:
        letters = tuple(
            (label, text)
            for label, text in self.letters
            if text and not REPEALED_RE.match(text)
        )
        text = "" if REPEALED_RE.match(self.text) else self.text
        if not text and not letters:
            return None
        return StatuteParagraph(number=self.number, text=text, letters=letters)


@dataclass(slots=True)
class _Article:
    number: str
    heading: str
    notes: tuple[str, ...]
    section_path: tuple[str, ...]
    paragraphs: list[_Paragraph] = field(default_factory=list)
    closed: bool = False

    def current(self) -> _Paragraph:
        if not self.paragraphs:
            self.paragraphs.append(_Paragraph("", ""))
        return self.paragraphs[-1]


class _Builder:
    """Walk an act page's paragraphs into articles."""

    def __init__(self) -> None:
        self.articles: list[ParsedArticle] = []
        self.repealed: list[str] = []
        self._article: _Article | None = None
        self._started = False
        self._structure: list[tuple[int, str]] = []
        self._expect_title = False
        self._headings: list[str] = []
        self._topic = ""
        self._next: _Block | None = None

    def run(self, blocks: list[_Block]) -> None:
        for position, block in enumerate(blocks):
            self._next = next(
                (
                    later
                    for later in blocks[position + 1 :]
                    if later.cells is not None or later.text
                ),
                None,
            )
            self._block(block)
        self._close()

    # -- structure and headings -------------------------------------------

    def _block(self, block: _Block) -> None:
        if block.cells is not None:
            self._row(block.cells)
            return
        text = block.text
        if not text:
            # A blank paragraph: what follows, unless numbered, is not the
            # article's (« Pubblicato nel BU », an annex).
            if self._article is not None:
                self._article.closed = True
            return
        runs = block.meaningful()
        if block.centred:
            self._centred(block, text)
            return
        self._expect_title = False
        if runs[0].kind == "bold":
            bold = _clean(runs[0].text)
            article = _ARTICLE_RE.match(bold)
            group = _RANGE_RE.match(bold)
            if article or group:
                self._start(article, group, runs[1:])
                return
            self._close()
            self._headings.append(bold.rstrip(" :"))
            return
        if self._article is None:
            # The provision an article applies (« (art. 1 LPA) »), the
            # preamble, the end of the act.
            return
        if block.indented:
            if not self._article.closed:
                self._item(text)
            return
        if runs[0].kind == "number":
            self._article.closed = False
        if self._article.closed:
            return
        current = self._article.current()
        following = self._next
        if (
            runs[0].kind != "number"
            and current.letters
            and following is not None
            and following.indented
            and not following.centred
        ):
            # « in seconda istanza: » between the items of an item.
            self._nest(text)
            return
        self._paragraph(runs)

    def _centred(self, block: _Block, text: str) -> None:
        structure = _STRUCTURE_RE.match(text)
        bold = all(run.kind == "bold" for run in block.meaningful())
        if bold and self._expect_title and self._structure:
            # The title of « Sezione 2 », even « Sezione di diritto civile ».
            rank, label = self._structure[-1]
            self._structure[-1] = (rank, f"{label} {text}")
            self._expect_title = False
            return
        if structure:
            self._close()
            self._started = True
            rank = _STRUCTURE_RANKS[structure.group("word").casefold()]
            self._push(rank, text)
            self._expect_title = True
            return
        if text.endswith(":"):
            # « decreta: », « hanno risoluto: »: the articles follow.
            self._close()
            self._started = True
            self._expect_title = False
            return
        self._expect_title = False
        if not self._started:
            return
        self._close()
        if bold:
            rank = 5 if _LETTER_HEADING_RE.match(text) else 6
            self._push(rank, text)

    def _push(self, rank: int, label: str) -> None:
        while self._structure and self._structure[-1][0] >= rank:
            self._structure.pop()
        self._structure.append((rank, label))
        self._headings = []
        self._topic = ""

    def _notes(self) -> tuple[str, tuple[str, ...]]:
        """The heading of the next article and the notes above it."""
        headings, self._headings = self._headings, []
        if not headings:
            return "", ()
        if _SUBNOTE_RE.match(headings[0]):
            notes = ([self._topic] if self._topic else []) + headings[:-1]
        else:
            self._topic = headings[0]
            notes = headings[:-1]
        return headings[-1], tuple(notes)

    # -- articles -----------------------------------------------------------

    def _start(
        self,
        article: re.Match[str] | None,
        group: re.Match[str] | None,
        runs: list[_Run],
    ) -> None:
        self._close()
        self._started = True
        heading, notes = self._notes()
        if article is None and group is not None:
            # A repealed group « Art. 9-16 … ».
            self._repeal(*_expand_range(group))
            return
        assert article is not None
        number = article.group("number").replace(" ", "")
        rest = list(runs)
        # « Art. 34 » then « bis » in superscript, blank superscripts.
        while rest and rest[0].kind == "number":
            suffix = _clean(rest[0].text)
            if suffix and not _SUFFIX_RE.match(suffix):
                break
            if suffix and number.isdigit():
                number += suffix
            rest.pop(0)
        self._article = _Article(
            number=number,
            heading=heading,
            notes=notes,
            section_path=tuple(label for _, label in self._structure),
        )
        if rest:
            self._paragraph(rest)

    def _paragraph(self, runs: list[_Run]) -> None:
        assert self._article is not None
        number = ""
        rest = list(runs)
        while rest and not _clean(rest[0].text):
            rest.pop(0)
        if rest and rest[0].kind == "number":
            written = _clean(rest.pop(0).text)
            match = _PARAGRAPH_NUMBER_RE.match(written)
            if match:
                number = match.group("number")
                if match.group("rest"):
                    rest.insert(0, _Run("text", match.group("rest")))
            elif written:
                rest.insert(0, _Run("text", written))
        text = _clean("".join(run.text for run in rest))
        self._article.paragraphs.append(_Paragraph(number, text))

    def _item(self, text: str) -> None:
        """A list item; one of another kind than the paragraph's first item
        (« - » under « a) », « 1. » under « a) », an unlabelled line) is
        written into the item before it."""
        assert self._article is not None
        label, item = _label(text)
        if not item or REPEALED_RE.match(item.rstrip(";,")):
            # « 4. …; »: a repealed item.
            return
        paragraph = self._article.current()
        kind = _label_kind(label)
        if paragraph.letters and kind != paragraph.top_kind:
            self._nest(render_item(label, item))
            return
        if not paragraph.letters:
            paragraph.top_kind = kind
        paragraph.letters.append((label, item))

    def _nest(self, text: str) -> None:
        assert self._article is not None
        paragraph = self._article.current()
        code, previous = paragraph.letters[-1]
        paragraph.letters[-1] = (code, f"{previous} {text}".strip())

    def _row(self, cells: list[str]) -> None:
        article = self._article
        values = [cell for cell in cells if cell]
        if article is None or article.closed or not values:
            return
        label, first = _label(values[0])
        paragraph = article.current()
        if label and not first and len(values) > 1:
            paragraph.letters.append((label, " ".join(values[1:])))
        else:
            paragraph.letters.append(("", " | ".join(values)))

    def _repeal(self, *numbers: str) -> None:
        for number in numbers:
            designation = normalize_article(number)
            if designation and designation not in self.repealed:
                self.repealed.append(designation)

    def _close(self) -> None:
        article, self._article = self._article, None
        if article is None:
            return
        designation = normalize_article(article.number)
        if not designation:
            return
        paragraphs = tuple(
            frozen
            for frozen in (
                paragraph.frozen() for paragraph in article.paragraphs
            )
            if frozen is not None
        )
        if not paragraphs:
            self._repeal(designation)
            return
        self.articles.append(
            ParsedArticle(
                article=designation,
                eid="",
                heading=article.heading,
                paragraphs=paragraphs,
                section_path=article.section_path,
                notes=article.notes,
            )
        )


def _header(blocks: list[_Block]) -> tuple[str, str, str]:
    """Title, abbreviation and version date from the centred header."""
    lines: list[str] = []
    abbreviation = ""
    version_date = ""
    for block in blocks:
        if block.cells is not None:
            continue
        text = block.text
        if _DATE_LINE_RE.match(text):
            version_date = _italian_date(text)
            break
        if not block.centred or not text:
            if lines:
                break
            continue
        if not all(run.kind == "bold" for run in block.meaningful()):
            continue
        whole = re.fullmatch(r"\((?P<abbreviation>[^()]+)\)", text)
        if whole:
            abbreviation = whole.group("abbreviation")
            continue
        lines.append(text)
    title = _clean(" ".join(lines))
    trailing = _ABBREVIATION_RE.search(title)
    if trailing and not abbreviation:
        abbreviation = trailing.group("abbreviation")
        title = title[: trailing.start()].strip()
    return title, _short_abbreviation(abbreviation), version_date


def _short_abbreviation(value: str) -> str:
    """``CQI`` for « Convenzione quadro intercantonale, CQI »."""
    return value.rsplit(",", 1)[-1].strip()


def _listing_parts(text: str) -> tuple[str, str]:
    """Title and abbreviation of a listing entry's title."""
    title = _LISTING_DATE_RE.sub("", text).strip()
    trailing = _ABBREVIATION_RE.search(title)
    if trailing is None:
        return title, ""
    return (
        title[: trailing.start()].strip(),
        _short_abbreviation(trailing.group("abbreviation")),
    )


def parse_rl_listing(document: str) -> tuple[CantonalListing, ...]:
    """The acts in force of the RL listing (``elenco-atti``), by number.

    The title keeps its abbreviation (« Legge sulla procedura
    amministrativa (LPAmm) »), without the act's date; ``key`` is the
    act's id on the platform.

    Raises
    ------
    CantonalParseError
        When the page lists no act.
    """
    acts: dict[str, CantonalListing] = {}
    for match in _LISTING_LINK_RE.finditer(document or ""):
        text = plain_text(match.group("text"))
        parts = _LISTING_TEXT_RE.match(text)
        if parts is None:
            continue
        number = parts.group("number")
        acts.setdefault(
            number,
            CantonalListing(
                number=number,
                title=_LISTING_DATE_RE.sub("", parts.group("title")).strip(),
                key=match.group("key"),
            ),
        )
    if not acts:
        raise CantonalParseError("not the RL listing")
    return tuple(acts[number] for number in sorted(acts))


def rl_page(key: str) -> str:
    """The act's page on the RL (with its table of contents)."""
    return f"{_BASE}/legge/num/{key}"


def parse_rl_act(
    document: str, number: str, key: str, *, title: str = ""
) -> CantonalActImport:
    """Read one act page (``legge-piatta``) of the RL.

    ``number`` and ``key`` are the act's listing entry; ``title`` is its
    listing title, used when the page's header has no title or
    abbreviation. The act's number is the page's own (``<h2>``), so that an
    answer for another act is noticed. An article whose paragraphs are all
    repealed (« … ») is left out and listed in ``repealed``.

    Raises
    ------
    CantonalParseError
        When the page is not an act of the RL.
    CantonalNoArticle
        When the act has no article.
    """
    page_number, blocks = _blocks(document or "")
    if not page_number:
        raise CantonalParseError(f"TI {number}: not an RL act")
    heading, abbreviation, version_date = _header(blocks)
    listed_title, listed_abbreviation = _listing_parts(title)
    builder = _Builder()
    builder.run(blocks)
    articles = unique_articles(builder.articles)
    if not articles:
        raise CantonalNoArticle(f"TI {page_number}: no article")
    kept = {article.article for article in articles}
    act_title = heading or listed_title or page_number
    return CantonalActImport(
        act=CantonalAct(
            canton="TI",
            number=page_number,
            titles=(("it", act_title),),
            abbreviations=(("it", abbreviation or listed_abbreviation),),
            page=rl_page(key),
        ),
        version_date=version_date,
        valid_until="",
        articles=(("it", articles),),
        repealed=tuple(
            number for number in builder.repealed if number not in kept
        ),
    )


class RlSource:
    """The acts of Ticino's Raccolta delle leggi
    (:class:`lr_fedlex.CantonalSource`), read with ``client``, whose hosts
    must include :data:`RL_HOST`."""

    def __init__(self, client: CantonalClient) -> None:
        self.client = client

    def fetch_index(self, canton: str) -> tuple[CantonalListing, ...]:
        """The acts in force of Ticino."""
        _check_canton(canton)
        return parse_rl_listing(
            self.client.get_text(_LISTING_URL, encoding="utf-8")
        )

    def fetch_act(
        self, canton: str, entry: CantonalListing
    ) -> CantonalActImport:
        """One act of Ticino (its ``legge-piatta`` page), read."""
        _check_canton(canton)
        if not entry.key.isdigit():
            raise CantonalParseError(f"TI {entry.number}: no RL id")
        return parse_rl_act(
            self.client.get_text(
                f"{_BASE}/legge-piatta/num/{entry.key}", encoding="utf-8"
            ),
            entry.number,
            entry.key,
            title=entry.title,
        )


def _check_canton(canton: str) -> None:
    if canton != "TI":
        raise ValueError(f"the RL publishes Ticino's acts, not {canton}'s")
