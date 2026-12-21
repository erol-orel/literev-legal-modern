"""Cantonal law of Zurich: the Zürcher Gesetzessammlung (LS).

Zurich publishes its systematic collection on ``www.zh.ch`` and the acts as
PDF files only, on ``www.notes.zh.ch`` (:data:`ZHLEX_HOSTS`):

* the listing of the acts in force is a JSON search answer, 15 acts a page,
  for each of the 14 volumes (``fileNumber``) of the collection
  (:func:`parse_zhlex_listing`);
* each act has a page on ``www.zh.ch`` with its metadata (the
  « Publikationsdatum », the date the current version was published) and a
  link to the PDF of the consolidated text (:func:`parse_zhlex_page`);
* the PDF is read from the size and position of each text run
  (:func:`parse_zhlex_pdf`): the body size is the most frequent size of the
  document, the article headings are the smaller margin notes beside the
  article (right on odd pages, left on even pages), the superscripts are
  paragraph numbers at the start of a line and footnote calls after a word
  (dropped), the section headings are bold lines of body size, and the
  endnotes (« Fassung gemäss … », « Aufgehoben durch … ») are small text in
  the body column (dropped). The page headers and footers are tagged as
  artifacts in the PDF; when they are not, the lines at the same height at
  the top or bottom of most pages are dropped instead.

Articles are ``§ 12.``, ``§ 4 a.`` or, in the constitution, ``Art. 12``. An
article left with nothing but its number (and a footnote call), or with
« . . . » only, is repealed; ``§§ 14 und 15.`` and ``§§ 27-29.`` list
repealed articles. When an act repeats articles after its own (the PBG's
« Anhang », provisions of a former version), the first occurrence is kept.

The acts become :class:`lr_fedlex.CantonalActImport` (German only), read by
:class:`ZhlexSource`.
"""

from __future__ import annotations

import html
import io
import math
import re

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import parse_qs, quote, urlencode, urlparse

from lr_contracts import StatuteParagraph

from .articles import expand_article_range, normalize_article
from .cantonal import (
    REPEALED_RE,
    CantonalAct,
    CantonalActImport,
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalParseError,
    plain_text,
)
from .parser import ParsedArticle

__all__ = [
    "ZHLEX_HOSTS",
    "ZHLEX_VOLUMES",
    "ZhlexSource",
    "parse_zhlex_listing",
    "parse_zhlex_page",
    "parse_zhlex_pdf",
    "zhlex_abbreviation",
]

#: The hosts of the collection: the listing and act pages, the PDF files.
ZHLEX_HOSTS = ("www.zh.ch", "www.notes.zh.ch")
#: The volumes (« Bände ») of the collection, each listed separately.
ZHLEX_VOLUMES = tuple(range(1, 15))
_SITE = "https://www.zh.ch"
_LISTING_URL = (
    f"{_SITE}/de/politik-staat/gesetze-beschluesse/gesetzessammlung/"
    "_jcr_content/main/lawcollectionsearch_312548694.zhweb-zhlex-ls."
    "zhweb-cache.json"
)
_PDF_URL = (
    "https://www.notes.zh.ch/appl/zhlex_r.nsf/WebView/{docid}/$File/{file}"
)

_ABBREVIATION_RE = re.compile(r"\(([^()]{1,30})\)\s*$")
_DT_DD_RE = re.compile(
    r"<dt[^>]*>(?P<term>.*?)</dt>\s*<dd[^>]*>(?P<value>.*?)</dd>", re.DOTALL
)
_DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_ATTACHMENT_RE = re.compile(
    r"href=[\"'](?P<url>https://www\.notes\.zh\.ch/[^\"']*OpenAttachment"
    r"[^\"']*)[\"']"
)
_DOCID_RE = re.compile(r"^[0-9A-Fa-f]{16,64}$")
_FILE_RE = re.compile(r"^[^/\\]+\.pdf$", re.IGNORECASE)

# Size classes, relative to the body size of the document.
_SUPERSCRIPT_MAX = 0.72
_SMALL_MAX = 0.94
_LARGE_MIN = 1.08

_LATIN = "bis|ter|quater|quinquies|sexies|septies|octies|novies|decies"
_PARA = "\x00"
_PARA_END = "\x01"
_ADJECTIVE_ENDINGS = ("isch", "lich")
# How the second half of a hyphenated word starts (« Verbindlich- keit »).
_SUFFIXES = ("keit", "ung", "tung", "tet", "ten", "tes", "ter")
_ARTICLE_RE = re.compile(
    r"^\s*(?:§|Art\.?)\s*(?P<number>\d{1,4}(?:\s*[a-z](?![a-zäöüß]))?"
    rf"(?:\s*(?:{_LATIN})\b)?)\s*\.?(?=\s|$|{_PARA})"
)
_ARTICLES_RE = re.compile(
    r"^\s*§§\s*(?P<first>\d{1,4}\s*[a-z]?)\s*(?P<sep>und|[-\u2013\u2212]|,)\s*"
    r"(?P<last>\d{1,4}\s*[a-z]?)\b"
)
_LETTER_RE = re.compile(r"^\s*(?P<label>[a-z]{1,2}|\d{1,2})\.(?=\s|$)")
_PARA_MARK_RE = re.compile(f"{_PARA}([^{_PARA_END}]*){_PARA_END}")
_PARA_NUMBER_RE = re.compile(r"^\d{1,2}[a-z]{0,6}$")
_SPACE_RE = re.compile(r"\s+")
_MARGIN_LABEL_RE = re.compile(r"^(?:[IVX]+|[A-Z]|\d{1,2}|[a-z])\.\s")
# A footnote call set in the size of the text it follows: digits glued to
# the end of a word.
_GLUED_CALL_RE = re.compile(r"(?<=[^\W\d_])\d{1,3}\b")
# Words after which a hyphen at the end of a line is a word's own hyphen
# (« Planungs- und Baugesetz »), not a hyphenation.
_CONJUNCTIONS = frozenset(
    {"und", "oder", "bzw", "bzw.", "sowie", "als", "noch", "bis", "resp."}
)
_KEYWORD_RE = re.compile(
    r"^(?:(?:\d+|[IVX]+)\.\s*)?(?P<word>Teil|Titel|Kapitel|Abschnitt|"
    r"Unterabschnitt)\b",
    re.IGNORECASE,
)
_HEADING_KINDS = (
    ("roman", re.compile(r"^[IVX]+[a-z]?\.(?:\s|$)")),
    ("upper", re.compile(r"^[A-Z][a-z]?\.(?:\s|$)")),
    ("digit", re.compile(r"^\d+[a-z]?\.(?:\s|$)")),
    ("lower", re.compile(r"^[a-z]{1,2}[.)](?:\s|$)")),
)


def zhlex_abbreviation(title: str) -> str:
    """The abbreviation at the end of a title, in parentheses: ``PBG`` for
    « Planungs- und Baugesetz (PBG) », ``GG`` for « … (Gemeindegesetz,
    GG) »; ``""`` without one."""
    match = _ABBREVIATION_RE.search(title or "")
    if match is None:
        return ""
    value = match.group(1).rsplit(",", 1)[-1].strip()
    if (
        not value
        or not any(char.isupper() for char in value)
        or value.casefold().startswith("vom ")
        or value[0].isdigit()
    ):
        return ""
    return value


def parse_zhlex_listing(
    payload: Any,
) -> tuple[tuple[CantonalListing, ...], int]:
    """The acts in force of one page of the listing, and the number of
    pages of the volume.

    ``key`` of each act is the path of its page on ``www.zh.ch``; an act
    with a withdrawal date is left out.

    Raises
    ------
    CantonalParseError
        When the answer is not a listing.
    """
    if not isinstance(payload, Mapping) or not isinstance(
        payload.get("data"), list
    ):
        raise CantonalParseError("not a ZH collection listing")
    acts: list[CantonalListing] = []
    for entry in payload["data"]:
        if not isinstance(entry, Mapping):
            continue
        number = str(entry.get("referenceNumber") or "").strip()
        link = str(entry.get("link") or "").strip()
        if not number or not link.startswith("/"):
            continue
        if str(entry.get("withdrawalDate") or "").strip():
            continue
        title = _SPACE_RE.sub(
            " ", str(entry.get("enactmentTitle") or "")
        ).strip()
        acts.append(
            CantonalListing(
                number=number, title=title, structured=True, key=link
            )
        )
    try:
        pages = int(payload.get("numberOfResultPages") or 0)
    except (TypeError, ValueError):
        pages = 0
    return tuple(acts), max(pages, 0)


def _iso(value: str) -> str:
    match = _DATE_RE.match(value.strip())
    if match is None:
        return ""
    day, month, year = match.groups()
    return f"{year}-{int(month):02d}-{int(day):02d}"


def parse_zhlex_page(page: str) -> tuple[str, str]:
    """The version date (« Publikationsdatum », ISO) and the address of the
    PDF of an act's page on ``www.zh.ch``.

    The PDF is linked as ``…/zhlex_r.nsf/OpenAttachment?Open&docid=…&file=…``;
    the address returned is the file's direct address
    (``…/zhlex_r.nsf/WebView/<docid>/$File/<file>``).

    Raises
    ------
    CantonalParseError
        When the page links no PDF.
    """
    metadata = {
        plain_text(match.group("term")): plain_text(match.group("value"))
        for match in _DT_DD_RE.finditer(page or "")
    }
    version_date = _iso(metadata.get("Publikationsdatum", ""))
    for match in _ATTACHMENT_RE.finditer(page or ""):
        url = html.unescape(match.group("url"))
        query = parse_qs(urlparse(url).query)
        docid = (query.get("docid") or [""])[0]
        name = (query.get("file") or [""])[0]
        if _DOCID_RE.match(docid) and _FILE_RE.match(name):
            return version_date, _PDF_URL.format(docid=docid, file=quote(name))
    raise CantonalParseError("no PDF linked on the ZH act page")


# --- PDF ------------------------------------------------------------------


@dataclass(slots=True)
class _Run:
    """One text run of a page: position of its start, size, weight."""

    page: int
    x: float
    y: float
    size: float
    bold: bool
    text: str
    kind: str = ""  # sup, small, body, large


@dataclass(slots=True)
class _Line:
    page: int
    y: float
    runs: list[_Run]

    @property
    def x(self) -> float:
        return min(
            (run.x for run in self.runs if run.text.strip()), default=0.0
        )


def _page_runs(page: Any, number: int) -> tuple[list[_Run], bool]:
    """The runs of one page, the artifacts (headers, footers) left out,
    and whether the page tags artifacts."""
    runs: list[_Run] = []
    pending: list[str] = []
    stack: list[str] = []
    tagged = False

    def operand(op: bytes, args: Any, cm: Any, tm: Any) -> None:
        nonlocal tagged
        if op in (b"BDC", b"BMC"):
            tag = str(args[0]) if args else ""
            stack.append(tag)
            tagged = tagged or tag == "/Artifact"
        elif op == b"EMC" and stack:
            stack.pop()

    def text(value: str, cm: Any, tm: Any, font: Any, size: float) -> None:
        if not value or "/Artifact" in stack:
            return
        value = value.replace("\n", " ").replace("\r", " ")
        scale = math.hypot(tm[0], tm[1]) * math.hypot(cm[0], cm[1])
        effective = float(size) * scale
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        if effective < 2.0 or (x == 0 and y == 0):
            # A run reported without its matrix: it takes the next one's.
            if value.strip():
                pending.append(value)
            return
        name = str((font or {}).get("/BaseFont", "")) if font else ""
        bold = "bold" in name.casefold() or "black" in name.casefold()
        for kept in pending:
            runs.append(_Run(number, x - 0.01, y, effective, bold, kept))
        pending.clear()
        runs.append(_Run(number, x, y, effective, bold, value))

    page.extract_text(visitor_text=text, visitor_operand_before=operand)
    return runs, tagged


def _body_size(runs: list[_Run]) -> float:
    sizes: Counter[float] = Counter()
    for run in runs:
        sizes[round(run.size, 1)] += len(run.text.strip())
    if not sizes:
        raise CantonalNoArticle("the PDF has no text")
    return sizes.most_common(1)[0][0]


def _classify(run: _Run, body: float) -> str:
    ratio = run.size / body
    if ratio < _SUPERSCRIPT_MAX:
        return "sup"
    if ratio < _SMALL_MAX:
        return "small"
    if ratio > _LARGE_MIN:
        return "large"
    return "body"


def _group_lines(runs: list[_Run], body: float) -> list[_Line]:
    """Runs grouped by page and baseline (superscripts join the line they
    are raised above), top to bottom, each line left to right."""
    lines: list[_Line] = []
    by_page: dict[int, list[_Run]] = {}
    for run in runs:
        by_page.setdefault(run.page, []).append(run)
    tolerance = 0.4 * body
    for page in sorted(by_page):
        ordered = sorted(
            by_page[page],
            key=lambda run: (
                -(run.y - (0.3 * body if run.kind == "sup" else 0))
            ),
        )
        current: list[_Line] = []
        for run in ordered:
            baseline = run.y - (0.3 * body if run.kind == "sup" else 0)
            if current and abs(current[-1].y - baseline) <= tolerance:
                current[-1].runs.append(run)
            else:
                current.append(_Line(page, baseline, [run]))
        for line in current:
            line.runs.sort(key=lambda run: run.x)
        lines.extend(current)
    return lines


def _drop_frames(lines: list[_Line], pages: int) -> list[_Line]:
    """Without tagged artifacts: drop the lines at the height shared by
    the top (or bottom) line of most pages, the running headers and
    footers."""
    if pages < 2:
        return lines
    tops: dict[int, float] = {}
    bottoms: dict[int, float] = {}
    for line in lines:
        tops[line.page] = max(tops.get(line.page, line.y), line.y)
        bottoms[line.page] = min(bottoms.get(line.page, line.y), line.y)
    frames: set[int] = set()
    for edges in (tops, bottoms):
        counts = Counter(round(value) for value in edges.values())
        for value, count in counts.items():
            if count >= max(2, 0.6 * len(edges)):
                frames.add(value)
    return [
        line
        for line in lines
        if not (
            round(line.y) in frames
            and line.y in (tops[line.page], bottoms[line.page])
        )
    ]


def _column(runs: list[_Run], body: float) -> dict[int, tuple[float, float]]:
    """The body column per page parity: left edge (the most frequent
    leftmost start of body text) and the rightmost start of body text."""
    lefts: dict[int, Counter[int]] = {0: Counter(), 1: Counter()}
    rights: dict[int, float] = {}
    per_page: dict[int, float] = {}
    for run in runs:
        if run.kind != "body" or not run.text.strip():
            continue
        per_page[run.page] = min(per_page.get(run.page, run.x), run.x)
        parity = run.page % 2
        rights[parity] = max(rights.get(parity, run.x), run.x)
    for page, left in per_page.items():
        lefts[page % 2][round(left)] += 1
    column: dict[int, tuple[float, float]] = {}
    for parity in (0, 1):
        other = 1 - parity
        counts = lefts[parity] or lefts[other]
        if not counts:
            continue
        left = float(counts.most_common(1)[0][0])
        right = rights.get(parity, rights.get(other, left))
        column[parity] = (left, right)
    return column


def _join(text: str, piece: str) -> str:
    """Two runs of one line joined: a space where the PDF leaves a gap
    without a space character (« § » « 4. », « Fr. » « 50 », « 20 » « 000 »)."""
    if not text:
        return piece
    if not piece:
        return text
    if text[-1].isspace() or piece[0].isspace():
        return text + piece
    if piece[0] in ".,;:)]»%\u2019'-\u2013" or text[-1] in "([«":
        return text + piece
    if text[-1] in ".,;:§" or (text[-1].isdigit() and piece[0].isdigit()):
        return f"{text} {piece}"
    return text + piece


def _line_text(runs: list[_Run], *, numbered: bool) -> str:
    """The text of a line's runs; a superscript at the start of the line,
    or after a gap, is a paragraph number (``\\x00n\\x01`` when
    ``numbered``); any other superscript is a footnote call, dropped."""
    text = ""
    previous: _Run | None = None
    for run in runs:
        if run.kind == "sup":
            value = run.text.strip()
            separated = (
                previous is None
                or not text.strip()
                or previous.text[-1:].isspace()
                or run.text[:1].isspace()
            ) and not (
                previous is not None
                and previous.kind == "sup"
                and previous.text.rstrip().endswith(",")
            )
            if numbered and separated and _PARA_NUMBER_RE.match(value):
                text = f"{text} {_PARA}{value}{_PARA_END} "
            previous = run
            continue
        text = _join(text, run.text)
        previous = run
    return text


def _clean(text: str) -> str:
    return _SPACE_RE.sub(" ", _PARA_MARK_RE.sub(" ", text)).strip()


def _continue(text: str, line: str) -> str:
    """``line`` appended to ``text``: a hyphenation at the end of ``text``
    is undone (« Be- » « siedlung »), a word's own hyphen kept: before a
    conjunction (« Planungs- » « und »), a capital (« UNO- »
    « Generalversammlung ») or after an adjective in ``-isch``, ``-lich``
    (« schweizerisch- » « italienischen », not « verpflich- » « tet »)."""
    line = line.strip()
    if not text:
        return line
    if not line:
        return text
    text = text.rstrip()
    if text.endswith("-") and len(text) > 1 and text[-2].isalpha():
        word = line.split(" ", 1)[0]
        if word.casefold() in _CONJUNCTIONS:
            return f"{text} {line}"
        stem = text[:-1].rsplit(" ", 1)[-1]
        compound = (
            stem[:1].islower()
            and stem.endswith(_ADJECTIVE_ENDINGS)
            and len(word) >= 6
            and not word.startswith(_SUFFIXES)
        )
        if line[0].islower() and not compound:
            return text[:-1] + line
        return text + line
    return f"{text} {line}"


def _heading_kind(text: str) -> str:
    keyword = _KEYWORD_RE.match(text)
    if keyword:
        return keyword.group("word").casefold()
    for kind, pattern in _HEADING_KINDS:
        if pattern.match(text):
            return kind
    return "other"


def _next_label(previous: str, label: str) -> bool:
    """Whether ``label`` continues an enumeration after ``previous``."""
    if not previous:
        return label in ("a", "1")
    if previous.isdigit() and label.isdigit():
        return int(label) == int(previous) + 1
    if previous.isalpha() and label.isalpha():
        if len(label) == 2 and len(previous) == 2:
            return ord(label[0]) - ord(previous[0]) in (1, 2)
        if len(label) == 2:
            return label == "aa"
        if len(previous) == 1 and len(label) == 1:
            return ord(label) - ord(previous) in (1, 2)
    return False


@dataclass(slots=True)
class _Paragraph:
    number: str
    text: str = ""
    letters: list[list[str]] = field(default_factory=list)


@dataclass(slots=True)
class _Article:
    designation: str
    page: int
    y: float
    path: tuple[str, ...]
    paragraphs: list[_Paragraph] = field(default_factory=list)
    heading: str = ""
    notes: tuple[str, ...] = ()


@dataclass(slots=True)
class _Section:
    kind: str
    text: str
    articles: int = 0
    lines: int = 0


class _Builder:
    """Articles assembled line by line."""

    def __init__(self) -> None:
        self.sections: list[_Section] = []
        self.articles: list[_Article] = []
        self.repealed: list[str] = []
        self.article: _Article | None = None
        self.heading: list[str] = []
        self.heading_at: tuple[int, float] | None = None

    def close_heading(self) -> None:
        if not self.heading:
            return
        text = _clean(" ".join(self.heading))
        self.heading = []
        self.heading_at = None
        if not text:
            return
        # A section with text but no article (a preamble) ends here.
        while (
            self.sections
            and not self.sections[-1].articles
            and self.sections[-1].lines
        ):
            self.sections.pop()
        kind = _heading_kind(text)
        kinds = [section.kind for section in self.sections]
        if kind in kinds:
            del self.sections[kinds.index(kind) :]
        self.sections.append(_Section(kind, text))

    def add_heading(self, line: _Line, text: str, body: float) -> None:
        self.article = None
        joined = (
            self.heading
            and self.heading_at is not None
            and self.heading_at[0] == line.page
            and self.heading_at[1] - line.y <= 1.35 * body
            and _heading_kind(text) == "other"
        )
        if not joined:
            self.close_heading()
        self.heading.append(text)
        self.heading_at = (line.page, line.y)

    def start_article(self, designation: str, line: _Line) -> _Article:
        self.close_heading()
        for section in self.sections:
            section.articles += 1
        self.article = _Article(
            designation,
            line.page,
            line.y,
            tuple(section.text for section in self.sections),
        )
        self.articles.append(self.article)
        return self.article

    def add_repealed(self, designations: list[str]) -> None:
        self.close_heading()
        self.article = None
        self.repealed.extend(designations)

    def body_line(self, text: str, indented: bool) -> None:
        """A line of the current article (or of a preamble)."""
        self.close_heading()
        article = self.article
        if article is None:
            if self.sections:
                self.sections[-1].lines += 1
            return
        stripped = text.lstrip()
        if stripped.startswith(_PARA):
            match = _PARA_MARK_RE.match(stripped)
            if match:
                article.paragraphs.append(_Paragraph(match.group(1)))
                self._text(_clean(stripped[match.end() :]), indented=False)
                return
        self._text(_clean(text), indented=indented)

    def _text(self, text: str, *, indented: bool) -> None:
        article = self.article
        if article is None or not text:
            return
        if not article.paragraphs:
            article.paragraphs.append(_Paragraph(""))
        paragraph = article.paragraphs[-1]
        letter = _LETTER_RE.match(text)
        previous = paragraph.letters[-1][0] if paragraph.letters else ""
        if (
            letter
            and not indented
            and _next_label(previous, letter.group("label"))
        ):
            paragraph.letters.append(
                [letter.group("label"), text[letter.end() :].strip()]
            )
            return
        if paragraph.letters:
            paragraph.letters[-1][1] = _continue(
                paragraph.letters[-1][1], text
            )
        else:
            paragraph.text = _continue(paragraph.text, text)


@dataclass(slots=True)
class _Margin:
    """One block of margin notes: where it starts, its notes (a block
    holds several when an article opens subdivisions: « I. Siedlungs- und
    Landschaftsplan », « A. Siedlungsplan », « 1. Siedlungs- und
    Bauentwicklungsgebiet »)."""

    page: int
    top: float
    bottom: float
    notes: list[str]


def _margin_text(text: str) -> str:
    """A margin line, footnote calls set in the note's own size dropped
    (« lungsgebiet27 »)."""
    return _GLUED_CALL_RE.sub("", text)


def _margin_blocks(lines: list[_Line], body: float) -> list[_Margin]:
    """The margin notes as blocks, a new note at each labelled line."""
    blocks: list[_Margin] = []
    for line in lines:
        text = _margin_text(_clean(_line_text(line.runs, numbered=False)))
        if not text:
            continue
        block = blocks[-1] if blocks else None
        if (
            block is not None
            and block.page == line.page
            and block.bottom - line.y <= 1.5 * body
        ):
            block.bottom = line.y
            if _MARGIN_LABEL_RE.match(text):
                block.notes.append(text)
            else:
                block.notes[-1] = _continue(block.notes[-1], text)
            continue
        blocks.append(_Margin(line.page, line.y, line.y, [text]))
    return blocks


def _attach_margins(
    articles: list[_Article], blocks: list[_Margin], body: float
) -> None:
    """Each article's heading (the last note of the block beside its first
    line) and notes (the labelled notes it falls under, outermost first)."""
    beside: dict[int, _Margin] = {}
    for block in blocks:
        for index, article in enumerate(articles):
            if article.page == block.page and abs(article.y - block.top) <= (
                0.4 * body
            ):
                beside.setdefault(index, block)
                break
    stack: list[tuple[str, str]] = []
    path: tuple[str, ...] | None = None
    for index, article in enumerate(articles):
        if article.path != path:
            stack = []
            path = article.path
        beside_article = beside.get(index)
        if beside_article is None:
            continue
        for note in beside_article.notes:
            kind = _heading_kind(note) if _MARGIN_LABEL_RE.match(note) else ""
            if not kind:
                stack = []
                continue
            kinds = [entry[0] for entry in stack]
            if kind in kinds:
                del stack[kinds.index(kind) :]
            stack.append((kind, note))
        last = beside_article.notes[-1]
        article.heading = last
        article.notes = tuple(note for _, note in stack if note is not last)


def _paragraphs(article: _Article) -> tuple[StatuteParagraph, ...]:
    kept: list[StatuteParagraph] = []
    for paragraph in article.paragraphs:
        letters = tuple(
            (label, text)
            for label, text in paragraph.letters
            if text and not REPEALED_RE.match(text)
        )
        text = paragraph.text.strip()
        if REPEALED_RE.match(text):
            if not letters:
                continue
            text = ""
        kept.append(StatuteParagraph(paragraph.number, text, letters))
    return tuple(kept)


def _read_pdf(data: bytes) -> list[_Run]:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        reader = PdfReader(io.BytesIO(data))
        runs: list[_Run] = []
        tagged = False
        pages = len(reader.pages)
        for number, page in enumerate(reader.pages):
            page_runs, page_tagged = _page_runs(page, number)
            runs.extend(page_runs)
            tagged = tagged or page_tagged
    except (PyPdfError, ValueError, KeyError, TypeError) as exc:
        raise CantonalParseError(f"unreadable PDF: {exc}") from exc
    if not tagged and runs:
        body = _body_size(runs)
        for run in runs:
            run.kind = _classify(run, body)
        kept = {
            id(run)
            for line in _drop_frames(_group_lines(runs, body), pages)
            for run in line.runs
        }
        runs = [run for run in runs if id(run) in kept]
    return runs


def parse_zhlex_pdf(
    data: bytes,
    *,
    number: str,
    title: str,
    abbreviation: str = "",
    page: str = "",
    version_date: str = "",
    valid_until: str = "",
) -> CantonalActImport:
    """Read the PDF of one act of the Zurich collection.

    Parameters
    ----------
    data
        The PDF file.
    number, title, abbreviation
        The act's systematic number, title and abbreviation (the listing's).
    page
        The act's page on ``www.zh.ch``.
    version_date, valid_until
        The version's dates (ISO), from the act's page.

    Returns
    -------
    CantonalActImport
        The act in German, its articles, the repealed ones.

    Raises
    ------
    CantonalParseError
        When the file is not a readable PDF.
    CantonalNoArticle
        When the act has no article.
    """
    runs = _read_pdf(data)
    if not runs:
        raise CantonalNoArticle(f"ZH {number}: the PDF has no text")
    body = _body_size(runs)
    for run in runs:
        run.kind = _classify(run, body)
    column = _column(runs, body)
    margin: list[_Run] = []
    text_runs: list[_Run] = []
    for run in runs:
        left, right = column.get(run.page % 2, (0.0, math.inf))
        outside = run.x < left - 0.5 * body or run.x > right + 0.3 * body
        if outside and run.kind in ("small", "sup"):
            margin.append(run)
        elif outside and run.kind == "body" and not run.text.strip("-\u2013 "):
            margin.append(run)  # a margin note's hyphen in body size
        else:
            text_runs.append(run)
    blocks = _margin_blocks(_group_lines(margin, body), body)
    lines = _group_lines(text_runs, body)
    builder = _Builder()
    started = False
    for line in lines:
        kinds = Counter[str]()
        for run in line.runs:
            if run.kind != "sup":
                kinds[run.kind] += len(run.text.strip())
        if not kinds or kinds["small"] > kinds["body"] + kinds["large"]:
            continue  # endnotes, footnotes, a lone footnote call
        left = column.get(line.page % 2, (line.x, line.x))[0]
        indented = line.x > left + 0.5 * body
        text = _line_text(line.runs, numbered=True)
        plain = _clean(text)
        repealed = _ARTICLES_RE.match(plain)
        if repealed and indented:
            first = normalize_article(repealed.group("first").replace(" ", ""))
            last = normalize_article(repealed.group("last").replace(" ", ""))
            if first and last:
                listed = (
                    [first, last]
                    if repealed.group("sep") in ("und", ",")
                    else expand_article_range(first, last) or [first, last]
                )
                builder.add_repealed(list(listed))
                started = True
                continue
        article = _ARTICLE_RE.match(text) if indented else None
        designation = (
            normalize_article(article.group("number").replace(" ", ""))
            if article is not None
            else None
        )
        if article is not None and designation:
            started = True
            builder.start_article(designation, line)
            builder.body_line(text[article.end() :], indented=False)
            continue
        words = [
            run for run in line.runs if run.kind != "sup" and run.text.strip()
        ]
        strong = sum(
            len(run.text.strip())
            for run in words
            if run.bold or run.kind == "large"
        )
        if (
            words
            and (words[0].bold or words[0].kind == "large")
            and strong >= 0.6 * sum(len(run.text.strip()) for run in words)
        ):
            # A heading, its source in regular type: « Übergangsbestimmung
            # zur Änderung vom 23. April 2012 (OS 68, 131) ».
            if started or all(run.kind != "large" for run in words):
                builder.add_heading(line, plain, body)
            continue
        if any(run.kind == "large" for run in words) and not started:
            continue
        builder.body_line(text, indented=indented)
    builder.close_heading()
    _attach_margins(builder.articles, blocks, body)
    seen: set[str] = set()
    articles: list[ParsedArticle] = []
    repealed_list: list[str] = []
    order: list[tuple[str, _Article | None]] = [
        (item.designation, item) for item in builder.articles
    ]
    order.extend((designation, None) for designation in builder.repealed)
    for designation, item in order:
        if designation in seen:
            continue
        seen.add(designation)
        paragraphs = _paragraphs(item) if item is not None else ()
        if not paragraphs:
            repealed_list.append(designation)
            continue
        assert item is not None
        articles.append(
            ParsedArticle(
                article=designation,
                eid="",
                heading=""
                if REPEALED_RE.match(item.heading)
                else item.heading,
                paragraphs=paragraphs,
                section_path=item.path,
                notes=tuple(
                    note for note in item.notes if not REPEALED_RE.match(note)
                ),
            )
        )
    if not articles:
        raise CantonalNoArticle(f"ZH {number}: no article")
    abbreviation = abbreviation.strip()
    return CantonalActImport(
        act=CantonalAct(
            canton="ZH",
            number=number,
            titles=(("de", title.strip()),),
            abbreviations=(("de", abbreviation),) if abbreviation else (),
            page=page,
        ),
        version_date=version_date,
        valid_until=valid_until,
        articles=(("de", tuple(articles)),),
        repealed=tuple(repealed_list),
    )


class ZhlexSource:
    """The acts of the Zurich collection (:class:`lr_fedlex.CantonalSource`),
    read with ``client`` (whose hosts include :data:`ZHLEX_HOSTS`)."""

    def __init__(self, client: CantonalClient) -> None:
        self.client = client

    def fetch_index(self, canton: str) -> tuple[CantonalListing, ...]:
        """The acts in force of Zurich, every volume and page, by number."""
        if canton != "ZH":
            raise ValueError(f"the ZH collection has no acts of {canton}")
        acts: dict[str, CantonalListing] = {}
        for volume in ZHLEX_VOLUMES:
            page = 1
            while True:
                query = urlencode({"fileNumber": volume, "page": page})
                entries, pages = parse_zhlex_listing(
                    self.client.get_json(f"{_LISTING_URL}?{query}")
                )
                for entry in entries:
                    acts.setdefault(entry.number, entry)
                if page >= pages or not entries:
                    break
                page += 1
        return tuple(acts[number] for number in sorted(acts))

    def fetch_act(
        self, canton: str, entry: CantonalListing
    ) -> CantonalActImport:
        """One act: its page on ``www.zh.ch``, then its PDF, read."""
        if canton != "ZH" or not entry.key.startswith("/"):
            raise CantonalParseError(f"not a ZH collection act: {entry}")
        page = f"{_SITE}{entry.key}"
        version_date, pdf = parse_zhlex_page(self.client.get_text(page))
        return parse_zhlex_pdf(
            self.client.get(pdf, accept="application/pdf").content,
            number=entry.number,
            title=entry.title,
            abbreviation=zhlex_abbreviation(entry.title),
            page=page,
            version_date=version_date,
        )
