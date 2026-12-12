"""A commentary's HTML, split into its numbered margin paragraphs.

The ``content`` of a commentary is a flat sequence of headings (``h2`` to
``h5``) and paragraphs. A margin paragraph (« Randziffer », « note
marginale », cited ``N.``) is a ``<p id="p12">`` that starts with
``<span class="paragraph-nr">12</span>`` (a few carry no id, or one
ending in a no-break space: the number span then decides, when it
opens the paragraph); the paragraphs and lists that
follow it without a number (enumerations, the text under each item)
belong to it until the next heading or numbered paragraph. Unnumbered
paragraphs after a heading are not commentary text: the bibliography
(« Literaturverzeichnis », « Bibliographie ») and the list of materials
close every commentary that way.

Footnotes are inline ``<footnote data-content="…">…</footnote>`` elements;
they are left out of the text (the platform's machine translations have
none), and counted per paragraph.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from html.parser import HTMLParser

_PARAGRAPH_ID_RE = re.compile(r"^p(\d+[a-z]?)$")
_NUMBER_RE = re.compile(r"\d+[a-z]?")
_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
_BLOCKS = frozenset({"p", "li", "blockquote", "tr", "dd", "dt", "div"})
_SPACE_RE = re.compile(
    "[ \t\r\f\v\N{NO-BREAK SPACE}\N{THIN SPACE}\N{NARROW NO-BREAK SPACE}]+"
)
_INVISIBLE_RE = re.compile(
    "[\N{SOFT HYPHEN}\N{ZERO WIDTH SPACE}\N{ZERO WIDTH NON-JOINER}"
    "\N{ZERO WIDTH JOINER}\N{ZERO WIDTH NO-BREAK SPACE}]"
)
_SPACE_BEFORE_PUNCTUATION_RE = re.compile(r" +([.,)\]])(?=\s|$)")


@dataclass(frozen=True, slots=True)
class MarginParagraph:
    """One numbered paragraph of a commentary.

    Attributes
    ----------
    number
        Its margin number as printed (``12``).
    text
        Its text, footnotes left out; the blocks that belong to it (list
        items) on their own lines.
    headings
        The headings above it, outermost first
        (``("IV. Subjektive Tatbestandselemente (Abs. 1 und 2)",
        "A. Natürliche Person als Steuersubjekt (Abs. 1)")``).
    footnotes
        How many footnotes the original paragraph carries.
    """

    number: str
    text: str
    headings: tuple[str, ...] = ()
    footnotes: int = 0

    @property
    def anchor(self) -> str:
        """The paragraph's anchor on the commentary page (``p12``)."""
        return f"p{self.number}"


def _clean(text: str) -> str:
    text = _INVISIBLE_RE.sub("", text)
    lines = [_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(line for line in lines if line)
    return _SPACE_BEFORE_PUNCTUATION_RE.sub(r"\1", text)


class _ContentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paragraphs: list[MarginParagraph] = []
        self._headings: dict[int, str] = {}
        self._heading_level = 0
        self._heading_text: list[str] = []
        self._number: str | None = None
        self._parts: list[str] = []
        self._footnotes = 0
        # Unnumbered blocks are kept only while a numbered paragraph is open.
        self._open = False
        self._skip = 0
        self._number_span = 0
        self._number_text: list[str] = []
        # A <p> without a margin id, nothing read in it yet: a number span
        # there opens a margin paragraph.
        self._bare_p = False

    # -- paragraphs --------------------------------------------------------

    def _close(self) -> None:
        if self._number is not None:
            text = _clean("".join(self._parts))
            if text:
                levels = sorted(self._headings)
                self.paragraphs.append(
                    MarginParagraph(
                        number=self._number,
                        text=text,
                        headings=tuple(self._headings[n] for n in levels),
                        footnotes=self._footnotes,
                    )
                )
        self._number = None
        self._parts = []
        self._footnotes = 0
        self._open = False

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if self._skip:
            if tag == "footnote":
                self._skip += 1
            return
        if tag == "footnote":
            self._skip = 1
            if self._open:
                self._footnotes += 1
            return
        if tag in _HEADINGS:
            self._close()
            self._bare_p = False
            self._heading_level = int(tag[1])
            self._heading_text = []
            return
        attributes = dict(attrs)
        if (
            tag == "span"
            and "paragraph-nr" in (attributes.get("class") or "").split()
        ):
            self._number_span = 1
            self._number_text = []
            return
        if self._number_span and tag == "span":
            self._number_span += 1
            return
        if tag == "p":
            match = _PARAGRAPH_ID_RE.match(
                (attributes.get("id") or "").strip()
            )
            if match:
                self._close()
                self._number = match.group(1)
                self._open = True
                self._bare_p = False
                return
            self._bare_p = True
        if tag == "br" or tag in _BLOCKS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._skip:
            if tag == "footnote":
                self._skip -= 1
            return
        if tag in _HEADINGS and self._heading_level:
            level = self._heading_level
            heading = _clean(" ".join(self._heading_text)).replace("\n", " ")
            self._headings = {
                n: text for n, text in self._headings.items() if n < level
            }
            if heading:
                self._headings[level] = heading
            self._heading_level = 0
            return
        if self._number_span and tag == "span":
            self._number_span -= 1
            if not self._number_span and self._bare_p:
                self._bare_p = False
                number = "".join(self._number_text).strip()
                if _NUMBER_RE.fullmatch(number):
                    self._close()
                    self._number = number
                    self._open = True
            return
        if tag in _BLOCKS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._number_span:
            self._number_text.append(data)
            return
        if data.strip():
            self._bare_p = False
        if self._heading_level:
            self._heading_text.append(data)
            return
        if self._open:
            self._parts.append(data)

    def close(self) -> None:
        super().close()
        self._close()


def parse_content(html: str) -> list[MarginParagraph]:
    """Split a commentary's ``content`` into its margin paragraphs.

    Parameters
    ----------
    html
        The ``content`` of a commentary (API detail).

    Returns
    -------
    list[MarginParagraph]
        The numbered paragraphs in their order; empty when the commentary
        has none (an introduction written without margin numbers).
    """
    parser = _ContentParser()
    parser.feed(html or "")
    parser.close()
    return parser.paragraphs


def count_footnotes(html: str) -> int:
    """How many footnotes a commentary's ``content`` holds."""
    return len(re.findall(r"<footnote\b", html or "", re.IGNORECASE))
