"""Cantonal law of Jura: the acts in force of the RSJU (``rsju.jura.ch``).

The *Recueil systématique jurassien* publishes every act as a PDF, in
French only. Three kinds of pages are read:

* the sitemap (``Sitemap.aspx?idn=9574``) lists the systematic categories,
  each a link ``List.aspx?idn=<category>&name=SubCategories``
  (:func:`parse_rsju_categories`); the abrogated texts
  (``name=Obsolete``) are left out;
* a category's list holds its acts in force, each an ``<li>`` with the
  systematic number, the title and the act's page
  ``/fr/viewdocument.html?idn=<category>&id=<act>``
  (:func:`parse_rsju_list`);
* the act's page with ``&download=1`` answers the PDF of the version in
  force, named ``<number>_<dd.mm.yyyy>.pdf`` after the date that version
  took effect (``Content-Disposition``).

The PDF is a Word document (:func:`parse_rsju_pdf`): the articles start
with a bold ``Article premier`` / ``Art. N``, their heading is a note in
the left margin (smaller, left of the text), paragraphs start with a
superscript number, items with ``a)``, and the titles, chapters and
sections are bold lines (``TITRE DEUXIEME : …``). Footnote calls are
superscripts ending with ``)`` (``21)``) and are dropped by their size and
position rather than by their text, since the bare text glues them to the
words (``Art. 621)`` is article 6 and note 21). The footnotes themselves,
listed after the act's signature in a smaller font, the repeated page
header (the systematic number) and footer (the page number) are dropped
too. Every size and position is relative to the document's body font.

The acts become :class:`lr_fedlex.CantonalActImport` (see
:mod:`lr_fedlex.cantonal`), read by :class:`RsjuSource`.
"""

from __future__ import annotations

import html
import io
import math
import re

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterator, Sequence
from urllib.parse import urljoin

from lr_contracts import StatuteParagraph

from .articles import article_sort_key, expand_article_range, normalize_article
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
from .parser import ParsedArticle

__all__ = [
    "RSJU_HOST",
    "RsjuSource",
    "parse_rsju_categories",
    "parse_rsju_list",
    "parse_rsju_pdf",
    "rsju_version_date",
]

#: The host of the Jura systematic collection.
RSJU_HOST = "rsju.jura.ch"
_BASE = f"https://{RSJU_HOST}"
#: The sitemap listing every category of the collection.
RSJU_SITEMAP_URL = f"{_BASE}/Scripts/Modules/Sitemap/Sitemap.aspx?idn=9574"
_LIST_URL = (
    f"{_BASE}/Scripts/Modules/CustomView/List.aspx?idn={{}}&name=SubCategories"
)

_CATEGORY_RE = re.compile(
    r"List\.aspx\?idn=(?P<idn>\d+)&(?:amp;)?name=(?P<name>\w+)"
)
_ITEM_RE = re.compile(
    r"<li\s+class=['\"]file_\d+['\"]\s*>\s*<a\s+href=['\"](?P<href>[^'\"]+)"
    r"['\"][^>]*>\s*<strong>(?P<number>.*?)</strong>\s*"
    r"<span>(?P<title>.*?)</span>",
    re.DOTALL | re.IGNORECASE,
)
_VIEW_RE = re.compile(
    r"^/fr/viewdocument\.html\?idn=\d+&id=\d+$", re.IGNORECASE
)
_NUMBER_RE = re.compile(r"^\d+(?:\.\d+)*[a-z]?$")
# "913.1_01.07.2026.pdf": the version's date in the file name.
_FILENAME_DATE_RE = re.compile(r"_(\d{2})\.(\d{2})\.(\d{4})\.pdf", re.I)

# -- PDF layout -----------------------------------------------------------
# A superscript of the text: a paragraph number (1, 1bis, 2a) or a
# footnote call (21)).
_SUPERSCRIPT_RE = re.compile(r"^\s*\d+[a-z]*\)?\s*$|^\s*[a-z]+\s*$")
_FOOTNOTE_RE = re.compile(r"^\d+\)$")
_PARAGRAPH_NUMBER_RE = re.compile(r"^\d+[a-z]*$")
_DESIGNATION = (
    r"\d+\s*[a-z]?\s*(?:bis|ter|quater|quinquies|sexies|septies|octies|"
    r"novies|nonies|decies)?"
)
# "Article premier", "Art. 12a", "Art. 39 à 42" (articles repealed together).
_ARTICLE_RE = re.compile(
    rf"^\s*(?:Article\s+(?P<first>premier|1er)|Art\.\s*(?P<number>{_DESIGNATION})"
    rf"(?:\s*(?:à|-|\u2013)\s*(?P<end>{_DESIGNATION}))?)(?![\w])",
    re.IGNORECASE,
)
# The levels of the structure, outermost first.
_LEVELS: tuple[tuple[str, ...], ...] = (
    ("LIVRE",),
    ("PARTIE",),
    ("TITRE",),
    ("CHAPITRE",),
    ("SECTION",),
    ("SOUS-SECTION", "SOUS SECTION", "PARAGRAPHE", "§"),
)
_KEYWORD_RE = re.compile(
    r"^\s*(?P<word>LIVRE|PARTIE|TITRE|CHAPITRE|SOUS[- ]SECTION|SECTION|"
    r"PARAGRAPHE|§)\b",
    re.IGNORECASE,
)
_ITEM_LABEL_RE = re.compile(
    r"^(?P<label>[a-z]{1,2}|\d{1,2}|[ivx]{1,5})\)\s+(?P<text>\S.*)$"
    r"|^(?P<number>\d{1,2})\.\s+(?P<ntext>\D.*)$"
    r"|^(?P<dash>[\u2013\u2014\u2022-])\s+(?P<dtext>\S.*)$"
)
# "Delémont, le 20 juin 2001": the signature, after the last article.
_SIGNATURE_RE = re.compile(
    r"^[A-ZÉÈ][\w'\u2019 -]{1,40},\s+le\s+\d{1,2}(?:er)?\s+\w+\s+\d{4}\s*$"
)
_SPACE_RE = re.compile(r"\s+")
# Font size ratios to the body font.
_SMALL = 0.9
_RISE = 0.6
_SAME = 0.95


def rsju_version_date(content_disposition: str) -> str:
    """ISO date of the version in a ``Content-Disposition`` header
    (``filename="913.1_01.07.2026.pdf"``), ``""`` without one."""
    match = _FILENAME_DATE_RE.search(content_disposition or "")
    if match is None:
        return ""
    day, month, year = match.groups()
    return f"{year}-{month}-{day}"


def parse_rsju_categories(page: str) -> tuple[str, ...]:
    """The category ids of the sitemap, in order, each once; the abrogated
    texts (``name=Obsolete``) left out.

    Raises
    ------
    CantonalParseError
        When the page lists no category.
    """
    categories: dict[str, None] = {}
    for match in _CATEGORY_RE.finditer(page or ""):
        if match.group("name") == "SubCategories":
            categories.setdefault(match.group("idn"), None)
    if not categories:
        raise CantonalParseError("not the RSJU sitemap")
    return tuple(categories)


def parse_rsju_list(page: str) -> tuple[CantonalListing, ...]:
    """The acts of one category's list, each once, in the list's order.

    ``key`` is the act's page (``/fr/viewdocument.html?idn=…&id=…``). A
    category holding only subcategories lists no act.
    """
    acts: dict[str, CantonalListing] = {}
    for match in _ITEM_RE.finditer(page or ""):
        number = plain_text(match.group("number"))
        href = html.unescape(match.group("href")).strip()
        if not _NUMBER_RE.match(number) or not _VIEW_RE.match(href):
            continue
        acts.setdefault(
            number,
            CantonalListing(
                number=number,
                title=plain_text(match.group("title")),
                key=href,
            ),
        )
    return tuple(acts.values())


# -- PDF ------------------------------------------------------------------


@dataclass(slots=True)
class _Run:
    """One piece of text the PDF draws: its baseline position, size and
    weight. ``sup`` marks a superscript (paragraph number, footnote call)."""

    text: str
    x: float
    y: float
    size: float
    bold: bool
    sup: bool = False


@dataclass(slots=True)
class _Line:
    """One line of the body text, its runs in reading order, and the
    margin note beside it."""

    page: int
    y: float
    runs: list[_Run]
    margin: str = ""

    @property
    def x(self) -> float:
        return min(
            (run.x for run in self.runs if run.text.strip()), default=0.0
        )

    @property
    def size(self) -> float:
        return max((run.size for run in self.runs if not run.sup), default=0.0)

    @property
    def text(self) -> str:
        return _join(run.text for run in self.runs if not run.sup)


def _join(parts: Iterator[str] | Sequence[str]) -> str:
    return _SPACE_RE.sub(" ", "".join(parts).replace("\u00a0", " ")).strip()


def _page_runs(page: Any) -> list[_Run]:
    """The text runs of one page, in the order the PDF draws them."""
    runs: list[_Run] = []

    def visit(
        text: str,
        cm: Sequence[float],
        tm: Sequence[float],
        font: Any,
        size: float,
    ) -> None:
        text = (text or "").replace("\n", "").replace("\r", "")
        if not text:
            return
        a, b, c, d, e, f = (float(value) for value in cm)
        _, _, tc, td, te, tf = (float(value) for value in tm)
        x = te * a + tf * c + e
        y = te * b + tf * d + f
        scale = math.hypot(tc * a + td * c, tc * b + td * d) or 1.0
        name = ""
        if font is not None:
            try:
                name = str(font.get("/BaseFont") or "")
            except AttributeError:
                name = ""
        runs.append(
            _Run(
                text=text,
                x=x,
                y=y,
                size=round(float(size or 0) * scale, 2),
                bold=bool(re.search(r"bold|black|heavy", name, re.I)),
            )
        )

    page.extract_text(visitor_text=visit)
    return runs


def _body_size(pages: list[list[_Run]]) -> float:
    """The most frequent font size, counted in characters."""
    sizes: Counter[float] = Counter()
    for runs in pages:
        for run in runs:
            if run.text.strip():
                sizes[round(run.size, 1)] += len(run.text.strip())
    if not sizes:
        return 0.0
    return sizes.most_common(1)[0][0]


def _page_lines(
    runs: list[_Run], body: float, height: float, page: int, number: str
) -> list[_Line]:
    """The body lines of one page, top to bottom, with their margin notes;
    the page header and footer dropped."""
    visible = [run for run in runs if run.text.strip()]
    body_runs = [run for run in visible if run.size >= body * _SAME]
    if not body_runs:
        return []
    left = min(run.x for run in body_runs)
    # The margin notes: left of the body text, in a smaller font.
    margin = [run for run in runs if run.x < left - 1.0]
    note_size = max(
        (run.size for run in margin if run.text.strip()), default=0
    )
    margin = [
        run
        for run in margin
        if not (
            run.size < note_size * _SMALL
            and _FOOTNOTE_RE.match(run.text.strip())
        )
        and (run.text.strip() or run.size >= note_size * _SMALL)
    ]
    text_runs = [run for run in runs if run.x >= left - 1.0]
    # Baselines: the runs that are not superscripts.
    for run in text_runs:
        run.sup = run.size < body * _SMALL and bool(
            _SUPERSCRIPT_RE.match(run.text)
        )
    anchors = [run for run in text_runs if run.text.strip() and not run.sup]
    baselines: list[float] = []
    for run in sorted(anchors, key=lambda item: -item.y):
        if not baselines or abs(baselines[-1] - run.y) > 1.0:
            baselines.append(run.y)
    lines: dict[float, list[_Run]] = {baseline: [] for baseline in baselines}

    def baseline_of(run: _Run) -> float | None:
        best: float | None = None
        for baseline in baselines:
            if abs(baseline - run.y) <= 1.0:
                return baseline
        if run.sup or run.size < body * _SMALL:
            # A superscript sits on the nearest baseline below it.
            for baseline in baselines:
                rise = run.y - baseline
                if 0 < rise <= body * _RISE and (
                    best is None or baseline > best
                ):
                    best = baseline
        return best

    for run in text_runs:
        baseline = baseline_of(run)
        if baseline is not None:
            lines[baseline].append(run)
    result = [
        _Line(
            page=page,
            y=baseline,
            runs=sorted(lines[baseline], key=lambda r: r.x),
        )
        for baseline in baselines
        if any(run.text.strip() for run in lines[baseline])
    ]
    # The repeated header (the act's number) and footer (the page number).
    if result and result[0].y > height * 0.85 and number in result[0].text:
        result.pop(0)
    if result and result[-1].y < height * 0.15 and result[-1].text.isdigit():
        result.pop()
    _attach_margin(result, margin, body)
    return result


def _attach_margin(lines: list[_Line], runs: list[_Run], body: float) -> None:
    """Give each block of margin text to the body line its top is level
    with."""
    rows: list[tuple[float, float, str]] = []
    for run in sorted(runs, key=lambda item: (-round(item.y, 0), item.x)):
        if rows and abs(rows[-1][0] - run.y) <= 1.0:
            y, size, text = rows[-1]
            rows[-1] = (y, max(size, run.size), text + run.text)
        else:
            rows.append((run.y, run.size, run.text))
    blocks: list[tuple[float, list[str]]] = []
    previous: tuple[float, float] | None = None
    for y, size, text in rows:
        if previous is not None and previous[0] - y <= 1.6 * max(
            size, previous[1]
        ):
            blocks[-1][1].append(text)
        else:
            blocks.append((y, [text]))
        previous = (y, size)
    for top, texts in blocks:
        note = _join(" ".join(texts))
        if not note or not lines:
            continue
        line = min(lines, key=lambda item: abs(item.y - top))
        if abs(line.y - top) <= 1.5 * body:
            line.margin = _join([line.margin, " ", note])


def _dehyphen(parts: list[str]) -> str:
    """Join lines of text: a line ending with a hyphen joins the next one
    without a space (« biens-fonds »)."""
    text = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if text.endswith("-") and len(text) > 1 and text[-2].isalpha():
            text += part
        else:
            text = f"{text} {part}" if text else part
    return text


@dataclass
class _Paragraph:
    number: str
    text: list[str] = field(default_factory=list)
    letters: list[tuple[str, list[str]]] = field(default_factory=list)


@dataclass
class _Article:
    designation: str
    heading: str
    section_path: tuple[str, ...]
    last: str = ""
    paragraphs: list[_Paragraph] = field(default_factory=list)


def _level(text: str) -> int | None:
    match = _KEYWORD_RE.match(text)
    if match is None:
        return None
    word = match.group("word").upper().replace(" ", "-")
    for level, words in enumerate(_LEVELS):
        if word in words:
            return level
    return None


def _finish(article: _Article) -> ParsedArticle | None:
    """The article read, ``None`` when every paragraph is repealed."""
    paragraphs: list[StatuteParagraph] = []
    for paragraph in article.paragraphs:
        text = _dehyphen(paragraph.text)
        letters = tuple(
            (label, item)
            for label, item in (
                (label, _dehyphen(parts)) for label, parts in paragraph.letters
            )
            if item and not REPEALED_RE.match(item)
        )
        if REPEALED_RE.match(text):
            if not letters:
                continue
            text = ""
        paragraphs.append(
            StatuteParagraph(
                number=paragraph.number, text=text, letters=letters
            )
        )
    if not paragraphs:
        return None
    return ParsedArticle(
        article=article.designation,
        eid="",
        heading=article.heading,
        paragraphs=tuple(paragraphs),
        section_path=article.section_path,
    )


def _content(runs: list[_Run]) -> list[_Run]:
    """The runs of a line, the footnote calls left out."""
    kept: list[_Run] = []
    for run in runs:
        if run.sup and _FOOTNOTE_RE.match(run.text.strip()):
            continue
        kept.append(run)
    return kept


def _split_number(runs: list[_Run]) -> tuple[str, list[_Run]]:
    """A paragraph number leading ``runs`` (a superscript, ``1bis`` too),
    and the runs after it."""
    index = 0
    while index < len(runs) and not runs[index].text.strip():
        index += 1
    number = ""
    while (
        index < len(runs)
        and runs[index].sup
        and (number + runs[index].text.strip())
        and _PARAGRAPH_NUMBER_RE.match(number + runs[index].text.strip())
    ):
        number += runs[index].text.strip()
        index += 1
    return number, runs[index:] if number else runs


def _split_designation(
    runs: list[_Run],
) -> tuple[str, str, list[_Run]] | None:
    """The article designation a line starts with (bold ``Art. 12a``), the
    last article of a range (``Art. 39 à 42``) or ``""``, and the runs after
    it; ``None`` when the line starts no article."""
    bold: list[_Run] = []
    index = 0
    while index < len(runs) and (
        runs[index].bold or not runs[index].text.strip()
    ):
        if not runs[index].sup:
            bold.append(runs[index])
        index += 1
    prefix = _join([run.text for run in bold])
    match = _ARTICLE_RE.match(prefix)
    if match is None:
        return None
    if match.group("first"):
        designation = "1"
    else:
        designation = normalize_article(match.group("number")) or ""
    if not designation:
        return None
    end = normalize_article(match.group("end") or "") or ""
    rest_text = prefix[match.end() :].strip()
    rest = runs[index:]
    if rest_text:
        rest = [
            _Run(rest_text, bold[-1].x, bold[-1].y, bold[-1].size, True),
            *rest,
        ]
    return designation, end, rest


def _read_lines(
    lines: list[_Line], body: float
) -> tuple[list[ParsedArticle], list[str]]:
    """The articles of the act's lines, and the repealed ones."""
    articles: list[ParsedArticle] = []
    repealed: list[str] = []
    path: list[tuple[int, str]] = []
    current: _Article | None = None
    heading_open = False
    skipping = False
    left = 0.0
    # The highest article number read, and whether the numbering started
    # again (the transitional provisions of the constitution: their own
    # articles 1, 2, ..., left out).
    highest = 0
    restarted = False

    def close() -> None:
        nonlocal current
        if current is None:
            return
        parsed = _finish(current)
        if parsed is None:
            repealed.extend(
                expand_article_range(current.designation, current.last)
                if current.last
                else [current.designation]
            )
        else:
            articles.append(parsed)
        current = None

    for line in lines:
        if line.size < body * _SAME:
            continue  # footnotes, tables in a small font
        runs = _content(line.runs)
        text = _join(run.text for run in runs if not run.sup)
        if not text and not any(run.sup for run in runs):
            continue
        designation = _split_designation(runs)
        visible = [run for run in runs if run.text.strip() and not run.sup]
        all_bold = bool(visible) and all(run.bold for run in visible)
        if designation is not None:
            close()
            skipping = False
            heading_open = False
            number, last, rest = designation
            key = article_sort_key(number)
            restarted = restarted or (highest > 1 and key <= 1)
            if restarted and key <= highest:
                skipping = True
                continue
            restarted = False
            highest = max(highest, article_sort_key(last or number))
            left = line.x
            current = _Article(
                designation=number,
                last=last,
                heading=line.margin,
                section_path=tuple(label for _, label in path),
            )
            _add_text(current, rest, line, left, body)
            continue
        if all_bold and line.size <= body * 1.05:
            level = _level(text)
            if level is not None:
                close()
                skipping = False
                path = [item for item in path if item[0] < level]
                path.append((level, text))
                heading_open = True
                continue
            if heading_open and path:
                level, label = path[-1]
                path[-1] = (level, _dehyphen([label, text]))
                continue
            if any(char.isalpha() for char in text) and text == text.upper():
                # A division without a keyword (« DISPOSITIONS FINALES »).
                close()
                skipping = False
                path = [(0, text)]
                heading_open = True
                continue
        heading_open = False
        if _SIGNATURE_RE.match(text):
            close()
            skipping = True
            continue
        if skipping or current is None:
            continue
        _add_text(current, runs, line, left, body)
    close()
    return articles, repealed


def _add_text(
    article: _Article, runs: list[_Run], line: _Line, left: float, body: float
) -> None:
    """Add one line of an article: a new paragraph, a new item, or more
    text of the last one."""
    number, rest = _split_number(runs)
    text = _join(run.text for run in rest)
    if number:
        article.paragraphs.append(_Paragraph(number=number))
    elif not article.paragraphs:
        article.paragraphs.append(_Paragraph(number=""))
    paragraph = article.paragraphs[-1]
    if not text or (not number and REPEALED_RE.match(text)):
        return  # a line « … »: something repealed
    item = _ITEM_LABEL_RE.match(text)
    if item is not None and not number:
        label = (
            item.group("label") or item.group("number") or item.group("dash")
        )
        body_text = (
            item.group("text") or item.group("ntext") or item.group("dtext")
        )
        if item.group("number") and not paragraph.letters:
            # "3. …" opening a paragraph is text unless a list started.
            if paragraph.text:
                paragraph.letters.append((label, [body_text]))
                return
        else:
            paragraph.letters.append((label, [body_text]))
            return
    if paragraph.letters and not number:
        last = paragraph.letters[-1][1]
        indented = line.x > left + 0.3 * body
        if indented or not _dehyphen(last).endswith("."):
            last.append(text)
            return
        # Text after a list: a paragraph of its own.
        article.paragraphs.append(_Paragraph(number="", text=[text]))
        return
    paragraph.text.append(text)


def parse_rsju_pdf(
    data: bytes, *, number: str, title: str, page: str, version_date: str
) -> CantonalActImport:
    """Read one act of the RSJU from its PDF.

    Parameters
    ----------
    data
        The PDF.
    number, title
        The act's systematic number and title (from the listing).
    page
        The act's page on ``rsju.jura.ch``.
    version_date
        ISO date the version took effect (from the file name).

    Returns
    -------
    CantonalActImport
        The act, its French articles and the repealed ones.

    Raises
    ------
    CantonalParseError
        When ``data`` is not a readable PDF.
    CantonalNoArticle
        When the PDF has no article (an act not published, a treaty
        written as running text).
    """
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        reader = PdfReader(io.BytesIO(data))
        pages = [_page_runs(item) for item in reader.pages]
        heights = [float(item.mediabox.height) for item in reader.pages]
    except (PyPdfError, ValueError, KeyError, TypeError, OSError) as exc:
        raise CantonalParseError(f"JU {number}: not a readable PDF") from exc
    body = _body_size(pages)
    lines: list[_Line] = []
    for index, runs in enumerate(pages):
        lines.extend(
            _page_lines(runs, body, heights[index], index + 1, number)
        )
    articles, repealed = _read_lines(lines, body)
    if not articles:
        raise CantonalNoArticle(f"JU {number}: no article")
    found = unique_articles(articles)
    kept = {article.article for article in found}
    return CantonalActImport(
        act=CantonalAct(
            canton="JU",
            number=number,
            titles=(("fr", _join(title)),),
            page=page,
        ),
        version_date=version_date,
        valid_until="",
        articles=(("fr", found),),
        repealed=tuple(
            dict.fromkeys(item for item in repealed if item not in kept)
        ),
    )


class RsjuSource:
    """The acts of Jura (:class:`lr_fedlex.CantonalSource`), read with
    ``client`` (whose hosts include :data:`RSJU_HOST`)."""

    def __init__(self, client: CantonalClient) -> None:
        self.client = client

    def fetch_index(self, canton: str) -> tuple[CantonalListing, ...]:
        """The acts in force of Jura: every category's list, by number."""
        if canton != "JU":
            raise CantonalParseError(f"RSJU has no acts of {canton}")
        acts: dict[str, CantonalListing] = {}
        for category in parse_rsju_categories(
            self.client.get_text(RSJU_SITEMAP_URL, encoding="utf-8")
        ):
            listing = self.client.get_text(
                _LIST_URL.format(category), encoding="utf-8"
            )
            for entry in parse_rsju_list(listing):
                acts.setdefault(entry.number, entry)
        return tuple(acts.values())

    def fetch_act(
        self, canton: str, entry: CantonalListing
    ) -> CantonalActImport:
        """One act of Jura: the PDF of its version in force, read."""
        if canton != "JU" or not _VIEW_RE.match(entry.key):
            raise CantonalParseError(f"{canton} {entry.number}: no RSJU page")
        page = urljoin(_BASE, entry.key)
        response = self.client.get(
            f"{page}&download=1", accept="application/pdf"
        )
        if not response.content.startswith(b"%PDF"):
            raise CantonalParseError(f"JU {entry.number}: not a PDF")
        return parse_rsju_pdf(
            response.content,
            number=entry.number,
            title=entry.title,
            page=page,
            version_date=rsju_version_date(
                response.headers.get("Content-Disposition", "")
            ),
        )
