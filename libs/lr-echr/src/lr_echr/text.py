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
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "hr", "img", "input", "link", "meta", "wbr"}
)
# ".s3CA22BA { font-family:Arial; text-transform:uppercase }"
_CSS_RULE_RE = re.compile(r"\.(?P<name>[\w-]+)\s*\{(?P<body>[^{}]*)\}")
_TEXT_TRANSFORM_RE = re.compile(
    r"text-transform\s*:\s*(?P<value>[a-z]+)", re.IGNORECASE
)
_SMALL_CAPS_RE = re.compile(r"font-variant\s*:\s*small-caps", re.IGNORECASE)
_TRANSFORMS = frozenset({"uppercase", "lowercase", "capitalize", "none"})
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
# Readability of extracted text, and function words for language detection.
_MIN_LETTER_SHARE = 0.5
# A truncation is only judged on a prose paragraph: long enough and mostly
# lower case (not a heading, a table row, a list of names or an operative
# part in capitals), without an operative formula.
_MIN_PROSE_LENGTH = 120
_MIN_LOWER_SHARE = 0.6
_OPERATIVE_RE = re.compile(
    r"\bD[EÉ]CLARES?\b|\bD[EÉ]CIDES?\b"
    r"|(?:^|\n|-\s)(?:d[ée]clare|declares|d[ée]cide|decides)\b"
)
_WORD_RE = re.compile(r"[^\W\d_]{2,}")
_STOPWORDS: dict[str, frozenset[str]] = {
    "fr": frozenset(
        "le la les des du de et est que qui dans pour une pas par sur au aux "
        "ce cette il elle ne sont été requérant requête".split()
    ),
    "en": frozenset(
        "the of and to in that is was for with by on as be which this are "
        "has applicant application".split()
    ),
    "de": frozenset(
        "der die das und ist nicht mit von den dem des zu sich auf für eine "
        "ein wird beschwerdeführer".split()
    ),
    "it": frozenset(
        "il di che la per non del della dei delle un una sono nel alla "
        "ricorrente gli".split()
    ),
}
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


def _style_transform(declarations: str) -> str | None:
    """Return the case transform a CSS declaration block applies, if any."""
    match = _TEXT_TRANSFORM_RE.search(declarations)
    if match and match.group("value").lower() in _TRANSFORMS:
        return match.group("value").lower()
    if _SMALL_CAPS_RE.search(declarations):
        return "uppercase"  # Small capitals read as capitals.
    return None


def _apply_transform(text: str, transform: str) -> str:
    if transform == "uppercase":
        return text.upper()
    if transform == "lowercase":
        return text.lower()
    if transform == "capitalize":
        return re.sub(r"(?<!\w)(\w)", lambda m: m.group(1).upper(), text)
    return text


class _TextExtractor(HTMLParser):
    """Collect text blocks from HTML while tracking lists and tables.

    Word marks headings with CSS (``text-transform:uppercase``, small
    capitals) on top of mixed-case source text; the transforms of the
    embedded stylesheet and inline styles are applied so the text reads as
    rendered ("FOR THOSE REASONS, THE COURT" rather than "the COURt").
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._fragments: list[str] = []
        self._skip_depth = 0
        # Open ordered/unordered lists: [type, next number] ("" for <ul>).
        self._lists: list[tuple[str, list[int]]] = []
        self._in_cell = False
        self._row_cells: list[str] = []
        # Class -> case transform from <style>, and the open elements'
        # transforms (inherited unless overridden).
        self._class_transforms: dict[str, str] = {}
        self._style_text: list[str] | None = None
        self._transforms: list[tuple[str, str]] = []

    # -- styles ------------------------------------------------------------

    def _transform(self) -> str:
        return self._transforms[-1][1] if self._transforms else "none"

    def _push_transform(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag in _VOID_TAGS:
            return
        transform: str | None = None
        attributes = dict(attrs)
        for name in (attributes.get("class") or "").split():
            transform = self._class_transforms.get(name, transform)
        inline = _style_transform(attributes.get("style") or "")
        transform = inline or transform or self._transform()
        self._transforms.append((tag, transform))

    def _pop_transform(self, tag: str) -> None:
        for index in range(len(self._transforms) - 1, -1, -1):
            if self._transforms[index][0] == tag:
                del self._transforms[index:]
                return

    def _read_stylesheet(self, css: str) -> None:
        for match in _CSS_RULE_RE.finditer(css):
            transform = _style_transform(match.group("body"))
            if transform:
                self._class_transforms[match.group("name")] = transform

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
            if tag == "style":
                self._style_text = []
            return
        if self._skip_depth:
            return
        self._push_transform(tag, attrs)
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
            if tag == "style" and self._style_text is not None:
                self._read_stylesheet("".join(self._style_text))
                self._style_text = None
            return
        if self._skip_depth:
            return
        self._pop_transform(tag)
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
        if self._style_text is not None:
            self._style_text.append(data)
        elif not self._skip_depth:
            self._fragments.append(_apply_transform(data, self._transform()))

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
    text = "\n\n".join(reflow(lines))
    return text if is_readable(text) else ""


def is_readable(text: str) -> bool:
    """Whether ``text`` looks like language rather than glyph noise.

    Some scans carry a text layer in a custom font encoding without a
    Unicode map: it extracts as runs of ``~``. Real OCR text, even noisy, is
    more than 90% letters (ignoring spaces); such layers are close to 0%.

    Parameters
    ----------
    text
        Extracted text.

    Returns
    -------
    bool
        ``True`` when at least half of the visible characters are letters
        and at least half of the tokens contain a word of two letters.
    """
    visible = [char for char in text if not char.isspace()]
    if not visible:
        return False
    letters = sum(char.isalpha() for char in visible)
    if letters < _MIN_LETTER_SHARE * len(visible):
        return False
    tokens = text.split()
    words = sum(1 for token in tokens if _WORD_RE.search(token))
    return words >= _MIN_LETTER_SHARE * len(tokens)


def language_scores(text: str) -> dict[str, int]:
    """Count the frequent function words of each language in ``text``.

    Parameters
    ----------
    text
        Any text; only its first 30,000 characters are read.

    Returns
    -------
    dict[str, int]
        Hits per language code (``fr``, ``en``, ``de``, ``it``).
    """
    words = [word.lower() for word in _WORD_RE.findall(text[:30000])]
    return {
        language: sum(word in stopwords for word in words)
        for language, stopwords in _STOPWORDS.items()
    }


def detect_language(text: str) -> str | None:
    """Return the language ``text`` is clearly written in, else ``None``.

    HUDOC labels some scanned decisions with the wrong language (the French
    and English entries of a Decisions and Reports scan share one text).
    The language is the one whose function words are most frequent, provided
    there are at least 20 hits and 1.5 times as many as the runner-up; a
    bilingual print (both versions on the page) returns ``None``.

    Parameters
    ----------
    text
        Plain text.

    Returns
    -------
    str | None
        ``fr``, ``en``, ``de`` or ``it``; ``None`` when unclear.
    """
    ranked = sorted(language_scores(text).items(), key=lambda kv: -kv[1])
    (best, hits), (_, runner_up) = ranked[0], ranked[1]
    if hits < 20 or hits < 1.5 * runner_up:
        return None
    return best


def ends_mid_sentence(text: str) -> bool:
    """Whether ``text`` stops in the middle of a sentence.

    Trailing OCR debris (page numbers, smudges: short or mostly non-letter
    paragraphs) is ignored. The last real paragraph counts as cut when it is
    prose (at least 120 characters, mostly lower case, no operative formula
    such as ``DECLARES THE APPLICATION INADMISSIBLE`` or ``- declares
    admissible``) and ends without sentence punctuation. Operative parts in
    capitals, lists of Commission members and the procedure tables that
    close Commission reports often lack a final full stop; they are not
    judged. Used to flag scans whose last pages are missing.

    Parameters
    ----------
    text
        Plain text.

    Returns
    -------
    bool
        ``True`` when the last paragraph is prose ending without ``.``,
        ``!``, ``?``, ``:``, ``;``, a closing quote or bracket.
    """
    paragraphs = [block.strip() for block in text.split("\n\n")]
    while paragraphs:
        last = paragraphs[-1]
        visible = [char for char in last if not char.isspace()]
        letters = sum(char.isalpha() for char in visible)
        if len(last) >= 20 and letters >= _MIN_LETTER_SHARE * len(visible):
            break
        paragraphs.pop()
    if not paragraphs:
        return False
    last = paragraphs[-1]
    alphabetic = [char for char in last if char.isalpha()]
    lower = sum(char.islower() for char in alphabetic)
    if len(last) < _MIN_PROSE_LENGTH:
        return False
    if lower < _MIN_LOWER_SHARE * len(alphabetic):
        return False
    if _OPERATIVE_RE.search(last):
        return False
    return last[-1] not in _TERMINAL_CHARS
