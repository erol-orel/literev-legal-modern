"""Convert HUDOC document HTML into clean plain text.

HUDOC serves the body of a judgment or decision as Word-generated HTML: one
``<p>`` per paragraph, inline ``<span>`` runs, ``<br>`` line breaks, numbered
operative provisions as ``<ol>`` lists, annex tables, an embedded ``<style>``
block and, behind Cloudflare, an injected ``<script>``. :func:`html_to_text`
keeps the reading order and the paragraph structure (paragraphs separated by
a blank line), restores the list numbering Word kept in the list markup, and
drops everything that is not text. :func:`pdf_to_text` reads the OCR text
layer of the PDF rendition of scanned documents.
"""

from __future__ import annotations

import io
import re

from html.parser import HTMLParser

from pypdf import PdfReader

_SKIP_TAGS = frozenset(
    {"script", "style", "head", "title", "noscript", "template", "svg"}
)
_BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "caption",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "html",
        "li",
        "main",
        "ol",
        "p",
        "pre",
        "section",
        "ul",
    }
)
_ROW_TAGS = frozenset({"table", "thead", "tbody", "tfoot", "tr"})
_CELL_TAGS = frozenset({"td", "th"})
# Characters Word uses for spacing that should read as a plain space.
_SPACE_RE = re.compile(r"[ \t\r\f\v\u00a0\u2000-\u200a\u202f\u205f\u3000]+")
# Characters that carry no text at all.
_INVISIBLE_RE = re.compile(r"[\u00ad\u200b\u200c\u200d\u2060\ufeff]")
# Typewriter line lengths, characters that end a sentence or a list entry,
# and the start of a new numbered paragraph ("1.", "A.", "(a)", "IV.", "-").
_WRAP_MIN = 45
_WRAP_MAX = 90
_TERMINAL_CHARS = frozenset('.:;!?\u00bb"\u201d)\u2026')
_NEW_PARAGRAPH_RE = re.compile(
    r"^(?:\d{1,3}\.|[A-Z]\.|[IVXL]+\.|\([0-9a-z]+\)|[-\u2013\u2022])\s"
)
# Page numbers and running headers of scanned PDFs: "23", "- 2 -",
# "23565/94 - 2 -".
_PAGE_FURNITURE_RE = re.compile(
    r"^(?:\d+/\d+\s*)?(?:-|\N{EN DASH})?\s*\d{1,3}\s*(?:-|\N{EN DASH})?$"
)
_ROMAN = (
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
)


def _roman(number: int) -> str:
    out = []
    for value, symbol in _ROMAN:
        while number >= value:
            out.append(symbol)
            number -= value
    return "".join(out)


def _alpha(number: int) -> str:
    letters = ""
    while number > 0:
        number, remainder = divmod(number - 1, 26)
        letters = chr(ord("a") + remainder) + letters
    return letters


def list_marker(list_type: str, number: int) -> str:
    """Return the label Word shows for item ``number`` of an ``<ol>``.

    Parameters
    ----------
    list_type
        The ``type`` attribute of the list (``1``, ``a``, ``A``, ``i``,
        ``I``).
    number
        One-based position of the item, including the list's ``start``.

    Returns
    -------
    str
        ``"4."`` for decimal lists and ``"(b)"``, ``"(B)"``, ``"(ii)"``,
        ``"(II)"`` for alphabetic and roman lists.
    """
    if number < 1:
        return f"{number}."
    if list_type == "a":
        return f"({_alpha(number)})"
    if list_type == "A":
        return f"({_alpha(number).upper()})"
    if list_type == "i":
        return f"({_roman(number)})"
    if list_type == "I":
        return f"({_roman(number).upper()})"
    return f"{number}."


def _normalise_block(text: str) -> str:
    text = _INVISIBLE_RE.sub("", text)
    lines = []
    for line in text.split("\n"):
        line = _SPACE_RE.sub(" ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _int_attr(value: str | None, *, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


class _TextExtractor(HTMLParser):
    """Collect text blocks from HTML while tracking lists and tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._fragments: list[str] = []
        self._skip_depth = 0
        # Open ordered/unordered lists: [type, next number] ("" for <ul>).
        self._lists: list[tuple[str, list[int]]] = []
        self._in_cell = False
        self._row_cells: list[str] = []

    # -- buffers ---------------------------------------------------------

    def _flush_block(self) -> None:
        block = _normalise_block("".join(self._fragments))
        self._fragments = []
        if block:
            self.blocks.append(block)

    def _close_cell(self) -> None:
        if not self._in_cell:
            return
        cell = _normalise_block("".join(self._fragments)).replace("\n", " ")
        self._fragments = []
        self._in_cell = False
        if cell:
            self._row_cells.append(cell)

    def _close_row(self) -> None:
        self._close_cell()
        if self._row_cells:
            self.blocks.append(" | ".join(self._row_cells))
        self._row_cells = []

    # -- HTMLParser hooks ------------------------------------------------

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag in _CELL_TAGS:
            # A new cell implicitly closes an unclosed previous one.
            self._close_cell()
            if not self._row_cells:
                self._flush_block()
            self._in_cell = True
            return
        if tag in _ROW_TAGS:
            self._close_row()
            self._flush_block()
            return
        if self._in_cell:
            # Inside a table cell paragraphs and breaks read as spaces so a
            # row stays on one line.
            if tag in _BLOCK_TAGS or tag == "br":
                self._fragments.append(" ")
            return
        if tag == "br":
            self._fragments.append("\n")
            return
        if tag not in _BLOCK_TAGS:
            return
        self._flush_block()
        if tag == "ol":
            attributes = dict(attrs)
            start = _int_attr(attributes.get("start"), default=1)
            self._lists.append((attributes.get("type") or "1", [start]))
        elif tag == "ul":
            self._lists.append(("", [0]))
        elif tag == "li":
            marker = self._next_marker()
            if marker:
                self._fragments.append(marker + " ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag in _CELL_TAGS:
            self._close_cell()
            return
        if tag in _ROW_TAGS:
            self._close_row()
            return
        if self._in_cell:
            if tag in _BLOCK_TAGS:
                self._fragments.append(" ")
            return
        if tag not in _BLOCK_TAGS:
            return
        self._flush_block()
        if tag in {"ol", "ul"} and self._lists:
            self._lists.pop()

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        # ``<p/>``, ``<ol/>``, ``<td/>`` open and close at once; ``<br/>`` is
        # only a line break.
        self.handle_starttag(tag, attrs)
        if tag != "br":
            self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._fragments.append(data)

    def close(self) -> None:
        super().close()
        self._close_row()
        self._flush_block()

    def _next_marker(self) -> str:
        """Return the number of the next ``<ol>`` item, ``""`` otherwise.

        Items of ``<ul>`` lists get no marker: Word exports numbered headings
        (``I.``, ``A.``) as bullet lists, so a bullet would be misleading.
        """
        if not self._lists:
            return ""
        list_type, counter = self._lists[-1]
        if not list_type:
            return ""
        number = counter[0]
        counter[0] = number + 1
        return list_marker(list_type, number)


def _is_heading(block: str) -> bool:
    """Whether ``block`` is a short all-capitals heading (``EN FAIT``)."""
    letters = [char for char in block if char.isalpha()]
    return (
        len(block) < _WRAP_MIN
        and len(letters) > 1
        and all(char.isupper() for char in letters)
    )


def is_hard_wrapped(blocks: list[str]) -> bool:
    """Whether ``blocks`` are typewriter lines rather than paragraphs.

    Older documents (Commission decisions, early judgments) were keyed in
    with a hard line break at the end of every line, which the HTML keeps as
    one ``<p>`` per line. Such documents have many blocks of typewriter line
    length that stop mid-sentence.

    Parameters
    ----------
    blocks
        Text blocks in reading order.

    Returns
    -------
    bool
        ``True`` when at least 30% of the single-line blocks look like
        wrapped lines.
    """
    lines = [block for block in blocks if "\n" not in block]
    if len(lines) < 20:
        return False
    wrapped = sum(
        1
        for line in lines
        if _WRAP_MIN <= len(line) <= _WRAP_MAX
        and line[-1] not in _TERMINAL_CHARS
    )
    return wrapped >= 0.3 * len(lines)


def reflow(blocks: list[str]) -> list[str]:
    """Join typewriter lines back into paragraphs.

    A line continues on the next block when it is long enough to have been
    wrapped, does not end a sentence (a ``;`` followed by a lower-case line
    does not) and the next block is neither a new numbered paragraph (up to
    three digits, so a wrapped year is not one) nor a short all-capitals
    heading. A line-end hyphen is kept and joined without a space.

    Parameters
    ----------
    blocks
        Text blocks of a hard-wrapped document.

    Returns
    -------
    list[str]
        The paragraphs.
    """
    paragraphs: list[str] = []
    last_line = ""
    for block in blocks:
        open_sentence = last_line[-1:] not in _TERMINAL_CHARS or (
            # "...chez sa soeur ;" / "que la police..." goes on.
            last_line.endswith(";") and block[:1].islower()
        )
        if (
            paragraphs
            and "\n" not in block
            and len(last_line) >= _WRAP_MIN
            and open_sentence
            and not _NEW_PARAGRAPH_RE.match(block)
            and not _is_heading(block)
        ):
            joiner = "" if last_line.endswith("-") else " "
            paragraphs[-1] = f"{paragraphs[-1]}{joiner}{block}"
        else:
            paragraphs.append(block)
        last_line = block.rsplit("\n", 1)[-1]
    return paragraphs


def html_to_text(html: str) -> str:
    """Return the readable text of a HUDOC HTML document.

    Parameters
    ----------
    html
        HTML as served by the HUDOC conversion endpoint (a fragment or a
        whole page).

    Returns
    -------
    str
        Plain text with one paragraph per block, paragraphs separated by a
        blank line and line breaks inside a paragraph kept as single
        newlines; typewriter line breaks of old documents are joined back
        into paragraphs. Empty when the HTML holds no text.
    """
    if not html or not html.strip():
        return ""
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    blocks = parser.blocks
    if is_hard_wrapped(blocks):
        blocks = reflow(blocks)
    return "\n\n".join(blocks)


def pdf_to_text(data: bytes) -> str:
    """Return the text layer of a HUDOC PDF as paragraphs.

    Older decisions are on HUDOC only as scans: their HTML body holds page
    images, while the PDF rendition carries the OCR text layer, one line per
    typed line. Running headers (``23565/94 - 2 -``) and page numbers are
    dropped and the lines are joined back into paragraphs with
    :func:`reflow`. OCR text keeps its recognition errors.

    Parameters
    ----------
    data
        The PDF file.

    Returns
    -------
    str
        Paragraphs separated by a blank line; empty when the PDF has no text
        layer.

    Raises
    ------
    ValueError
        When the data is not a readable PDF.
    """
    if not data:
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:  # pypdf raises many types on broken files
        raise ValueError(f"unreadable PDF: {exc}") from exc
    lines = []
    for page in pages:
        for raw_line in page.split("\n"):
            line = _normalise_block(raw_line)
            if line and not _PAGE_FURNITURE_RE.match(line):
                lines.append(line)
    return "\n\n".join(reflow(lines))
