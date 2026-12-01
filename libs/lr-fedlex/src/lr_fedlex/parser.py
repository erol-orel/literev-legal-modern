"""Split a Fedlex Akoma Ntoso (XML) act into articles.

Fedlex publishes every consolidated version of an act as Akoma Ntoso 3.0 XML.
The structure this parser relies on (checked on all catalogue acts in fr, de
and it):

* ``<article eId="art_429">`` with ``<num>``, an optional ``<heading>`` and
  ``<paragraph eId="art_429/para_1">`` children. A paragraph has a ``<num>``
  (absent for a single unnumbered paragraph) and a ``<content>`` holding ``<p>``
  or a ``<blockList>`` (``<listIntroduction>`` + ``<item>`` with a ``<num>``
  label such as ``a.``, ``a)`` or ``1.``; items can nest).
* Inserted articles have ids such as ``art_55_a`` or ``art_269_bis``; the id
  is also the anchor of the article on www.fedlex.admin.ch.
* Footnotes (amendment history) are ``<authorialNote>`` elements; they are
  dropped from the text.
* Articles without their own ``<heading>`` (Criminal Code, Civil Code, ...)
  take the marginal note from the nearest ``<level>`` container.
* Repealed articles keep only a footnote, ``…`` or the word *Abrogé* /
  *Aufgehoben* / *Abrogato*; several repealed articles can share one element
  (``Art. 105 à 107``). They are reported in :attr:`ParsedAct.repealed` and
  not returned as articles. Repealed paragraphs and list items are dropped.
* Separately numbered final and transitional provisions live in
  ``disp_u<n>`` blocks. The Civil Code's final title is kept, its articles
  designated ``"<n> Tit. fin."``; the other blocks are reported in
  :attr:`ParsedAct.skipped`.

Two defects of the published files are handled (seen in the Italian LDIP):
when the element id and the printed number disagree (``Art. 180`` with
``eId="art_180_b"``) the printed number wins and the id remains the anchor;
an article nested at the end of the previous one (a ``<p>`` reading only
``Art. 180b`` followed by its paragraphs) is cut off and reported in
:attr:`ParsedAct.skipped`.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # nosec B405 - official Fedlex XML

from dataclasses import dataclass, field

from lr_contracts import StatuteParagraph

from .articles import (
    FINAL_TITLE,
    LATIN_SUFFIXES,
    expand_article_range,
    normalize_article,
)

__all__ = [
    "FedlexParseError",
    "ParsedAct",
    "ParsedArticle",
    "article_text",
    "parse_act",
]

AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_NS = f"{{{AKN_NS}}}"
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

# "…", "Abrogé", "Aufgehoben", "Abrogati", optionally after the number of a
# repealed group ("4 und <sup>5</sup> …" reads "5 …"), or nothing at all.
_REPEALED_RE = re.compile(
    r"^(?:(?:\d+[a-z]*\s*)?"
    r"(?:…|\.\.\.|abrog(?:é|ée|és|ées|ato|ata|ati|ate)|aufgehoben)\.?)?$",
    re.IGNORECASE,
)
# A label made of a number or letters ("1", "a", "abis", "iv"), rendered
# "a. text"; longer labels ("für Witwen und Witwer:") are rendered as is.
_SHORT_LABEL_RE = re.compile(r"^(?:\d+[a-z]*|[a-z]{1,4})$", re.IGNORECASE)
_ENCLOSED_LABEL_RE = re.compile(r"^\(?\s*([^()]*?)\s*[.)]?$")
_FINAL_TITLE_HEADING_RE = re.compile(
    r"^\s*(?:titre\s+final|schlusstitel|titolo\s+finale)\b", re.IGNORECASE
)
_LIST_CONNECTOR_RE = re.compile(r"\s(?:et|und|e)\s", re.IGNORECASE)
_SUPPLEMENT_RE = re.compile(r"^disp_u\d+$")
_SPACE_RE = re.compile(r"\s+")
_SUBDIVISION_NUM_RE = re.compile(r"^\s*(\d+[a-z]*)\s*\.\s*")
_LATIN = "|".join(sorted((*LATIN_SUFFIXES, "nonies"), key=len, reverse=True))
_EMBEDDED_HEADER_RE = re.compile(
    rf"^Art\.?\s*(\d+[a-z]?(?:{_LATIN})?)$", re.IGNORECASE
)
# An article number with its attached suffix ("55a", "269bis", "64abis");
# "Art. 105 a 107" (Italian range) must not read as "105a".
_NUM_DESIGNATION_RE = re.compile(
    rf"(?<!\d)\d+(?!\d)(?:[a-z](?:{_LATIN})?(?![a-z])|(?:{_LATIN})(?![a-z]))?"
    r"(?![a-z])",
    re.IGNORECASE,
)


class FedlexParseError(ValueError):
    """The document is not a Fedlex Akoma Ntoso act."""


@dataclass(frozen=True, slots=True)
class ParsedArticle:
    """One article of an act, in the act's language.

    ``article`` is the canonical designation (``429``, ``55a``, ``269bis``,
    ``1 Tit. fin.``) and ``eid`` the Fedlex element id, which is the article
    anchor on www.fedlex.admin.ch.
    """

    article: str
    eid: str
    heading: str
    paragraphs: tuple[StatuteParagraph, ...]
    section_path: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        """Full article text, one line per paragraph."""
        return article_text(self.paragraphs)


@dataclass(frozen=True, slots=True)
class ParsedAct:
    """An act parsed from one Fedlex XML manifestation."""

    sr: str
    lang: str
    version_date: str
    title: str
    abbreviation: str
    articles: tuple[ParsedArticle, ...]
    repealed: tuple[str, ...] = field(default_factory=tuple)
    skipped: tuple[str, ...] = field(default_factory=tuple)


def render_item(label: str, text: str) -> str:
    """``("a", "text")`` -> ``"a. text"``; unlabelled items keep their text."""
    if not label:
        return text
    if _SHORT_LABEL_RE.match(label):
        return f"{label}. {text}"
    return f"{label} {text}"


def article_text(paragraphs: tuple[StatuteParagraph, ...]) -> str:
    """Render paragraphs as text: one line per paragraph, items inline."""
    lines = []
    for paragraph in paragraphs:
        parts = [paragraph.number, paragraph.text]
        parts.extend(
            render_item(label, text) for label, text in paragraph.letters
        )
        lines.append(" ".join(part for part in parts if part))
    return "\n".join(lines)


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _clean(text: str) -> str:
    return _SPACE_RE.sub(" ", text).strip()


def _table_text(table: ET.Element) -> str:
    rows = []
    for row in table.iter(f"{_NS}tr"):
        cells = [
            _text(cell) for cell in row if _local(cell.tag) in ("td", "th")
        ]
        cells = [cell for cell in cells if cell]
        if cells:
            rows.append(" | ".join(cells))
    return "; ".join(rows)


def _collect(element: ET.Element, parts: list[str]) -> None:
    """Append the text of ``element`` (without footnotes) to ``parts``."""
    name = _local(element.tag)
    if name in ("authorialNote", "placeholder"):
        # Footnotes and editorial placeholders such as "[tab]".
        return
    if name == "table":
        parts.append(f" {_table_text(element)} ")
        return
    if name == "br":
        parts.append(" ")
    if element.text:
        parts.append(element.text)
    for child in element:
        _collect(child, parts)
        if child.tail:
            parts.append(child.tail)


def _text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    parts: list[str] = []
    _collect(element, parts)
    return _clean("".join(parts))


def _is_repealed(text: str) -> bool:
    return bool(_REPEALED_RE.match(text.strip()))


def _label(num: ET.Element | None) -> str:
    """``"a. "``, ``"a) "``, ``"1."``, ``"(1)"`` -> ``a``, ``a``, ``1``, ``1``."""
    text = _text(num)
    enclosed = _ENCLOSED_LABEL_RE.match(text)
    if enclosed is not None:
        return enclosed.group(1)
    return text.rstrip(" .)").strip()


def _item_text(item: ET.Element) -> str:
    """Text of a list item, with nested lists rendered inline."""
    parts: list[str] = []
    for child in item:
        name = _local(child.tag)
        if name == "num":
            continue
        if name == "blockList":
            parts.append(_inline_list(child))
        else:
            parts.append(_text(child))
    return _clean(" ".join(part for part in parts if part))


def _inline_list(block: ET.Element) -> str:
    parts: list[str] = []
    for child in block:
        name = _local(child.tag)
        if name == "item":
            text = _item_text(child)
            if text and not _is_repealed(text):
                label = _label(child.find(f"{_NS}num"))
                parts.append(render_item(label, text))
        else:
            parts.append(_text(child))
    return _clean(" ".join(part for part in parts if part))


def _content_parts(
    content: ET.Element,
) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Split paragraph content into its own text and its list items."""
    texts: list[str] = []
    letters: list[tuple[str, str]] = []
    for child in content:
        if _local(child.tag) != "blockList":
            texts.append(_text(child))
            continue
        for part in child:
            if _local(part.tag) == "item":
                text = _item_text(part)
                if text and not _is_repealed(text):
                    letters.append((_label(part.find(f"{_NS}num")), text))
            else:
                texts.append(_text(part))
    if content.text and content.text.strip():
        texts.insert(0, content.text)
    return _clean(" ".join(t for t in texts if t)), tuple(letters)


def _sup_numbered(content: ET.Element) -> list[tuple[str, ET.Element]] | None:
    """``<p><sup>1</sup> ...</p><p><sup>2</sup> ...</p>`` -> numbered parts.

    Some older consolidations (the Civil Code's final title) mark paragraph
    numbers with ``<sup>`` inside the paragraph text instead of ``<num>``.
    """
    paras = [child for child in content if _local(child.tag) == "p"]
    if len(paras) != len(content) or len(paras) < 2:
        return None
    numbered = []
    for para in paras:
        first = para[0] if len(para) else None
        if (
            first is None
            or _local(first.tag) != "sup"
            or (para.text or "").strip()
            or not re.fullmatch(r"\d+[a-z]*", _text(first))
        ):
            return None
        numbered.append((_text(first), para))
    return numbered


def _paragraphs(element: ET.Element) -> list[StatuteParagraph]:
    """Paragraphs of a ``<paragraph>`` element (usually exactly one)."""
    number = _label(element.find(f"{_NS}num"))
    content = element.find(f"{_NS}content")
    if content is None:
        # Some paragraphs carry their text directly.
        content = element
    if not number:
        split = _sup_numbered(content)
        if split:
            result = []
            for sup_number, para in split:
                text = _text(para)
                text = text[len(sup_number) :].strip()
                result.append(StatuteParagraph(number=sup_number, text=text))
            return result
    if content is element:
        text = _clean(
            " ".join(
                _text(child)
                for child in element
                if _local(child.tag) not in ("num", "heading")
            )
        )
        letters: tuple[tuple[str, str], ...] = ()
    else:
        text, letters = _content_parts(content)
    return [StatuteParagraph(number=number, text=text, letters=letters)]


def _subdivision_paragraph(
    subdivision: ET.Element, position: int
) -> StatuteParagraph:
    """One numbered transitional provision (Cst. art. 196/197 ``ch. n``)."""
    heading = _text(subdivision.find(f"{_NS}heading"))
    match = _SUBDIVISION_NUM_RE.match(heading)
    if match:
        number = match.group(1)
        heading = heading[match.end() :].strip()
    else:
        number = str(position)
    parts = [heading] if heading else []
    for child in subdivision:
        if _local(child.tag) != "paragraph":
            continue
        for paragraph in _paragraphs(child):
            if _paragraph_repealed(paragraph):
                continue
            pieces = [paragraph.number, paragraph.text]
            pieces.extend(
                render_item(label, text) for label, text in paragraph.letters
            )
            parts.append(" ".join(piece for piece in pieces if piece))
    return StatuteParagraph(number=number, text=_clean(" ".join(parts)))


def _paragraph_repealed(paragraph: StatuteParagraph) -> bool:
    return not paragraph.letters and _is_repealed(paragraph.text)


def _article_paragraphs(article: ET.Element) -> list[StatuteParagraph]:
    paragraphs: list[StatuteParagraph] = []
    subdivision_count = 0
    for child in article:
        name = _local(child.tag)
        if name in ("num", "heading"):
            continue
        if name == "paragraph":
            paragraphs.extend(_paragraphs(child))
        elif name == "subdivision":
            subdivision_count += 1
            paragraphs.append(_subdivision_paragraph(child, subdivision_count))
        elif name == "content":
            inner = [p for p in child if _local(p.tag) == "paragraph"]
            if inner:
                for paragraph in inner:
                    paragraphs.extend(_paragraphs(paragraph))
            else:
                paragraphs.extend(_paragraphs(child))
        else:
            text = _text(child)
            if text:
                paragraphs.append(StatuteParagraph(number="", text=text))
    return [p for p in paragraphs if not _paragraph_repealed(p)]


def _eid_designations(eid: str) -> list[str]:
    """``art_55_a`` -> ``["55a"]``; ``art_105_107`` -> ``["105", "107"]``."""
    local = eid.rsplit("/", 1)[-1]
    if not local.startswith("art_"):
        return []
    designations: list[str] = []
    for token in local[4:].split("_"):
        if token.isdigit():
            designations.append(token)
        elif token.isalpha() and designations:
            designations[-1] += token.lower()
        else:
            return []
    normalized = [normalize_article(value) for value in designations]
    return [value for value in normalized if value]


def _num_designations(num_text: str) -> list[str]:
    """``Art. 55a`` -> ``["55a"]``; ``Art. 105 à 107`` -> ``["105", "107"]``."""
    normalized = [
        normalize_article(match.group(0))
        for match in _NUM_DESIGNATION_RE.finditer(num_text)
    ]
    return [value for value in normalized if value]


def _designations(article: ET.Element) -> list[str]:
    num_text = _text(article.find(f"{_NS}num"))
    from_eid = _eid_designations(article.get("eId", ""))
    from_num = _num_designations(num_text)
    values = from_eid or from_num
    if from_eid and len(from_num) == len(from_eid) and from_num != from_eid:
        # The printed number wins over a mislabelled id (the Italian LDIP
        # has "Art. 180" with eId art_180_b); the id stays the URL anchor.
        values = from_num
    if len(values) != 2:
        return values
    if _LIST_CONNECTOR_RE.search(num_text):
        return values
    return expand_article_range(values[0], values[1])


def _cut_embedded_article(article: ET.Element) -> list[str]:
    """Remove an article wrongly nested inside ``article``.

    Some Fedlex files nest the next article inside the previous one: a
    paragraph ends with a ``<p>`` that reads only ``Art. 180b``, followed by
    that article's paragraphs (Italian LDIP). Everything from that line on
    is removed so the host article keeps only its own text; the embedded
    designation is returned so it can be reported.
    """
    children = list(article)
    for index, child in enumerate(children):
        if _local(child.tag) != "paragraph":
            continue
        content = child.find(f"{_NS}content")
        if content is None:
            continue
        nodes = list(content)
        for position, node in enumerate(nodes):
            if _local(node.tag) != "p":
                continue
            match = _EMBEDDED_HEADER_RE.match(_text(node))
            if match is None:
                continue
            for removed in nodes[position:]:
                content.remove(removed)
            for later in children[index + 1 :]:
                article.remove(later)
            designation = normalize_article(match.group(1))
            return [designation] if designation else []
    return []


@dataclass
class _Walker:
    articles: list[ParsedArticle] = field(default_factory=list)
    repealed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)

    def walk(
        self,
        element: ET.Element,
        path: tuple[str, ...],
        level_heading: str,
        suffix: str,
    ) -> None:
        for child in element:
            name = _local(child.tag)
            if name == "article":
                self.article(child, path, level_heading, suffix)
                continue
            if name in ("num", "heading", "subheading", "intro", "wrapUp"):
                continue
            eid = child.get("eId", "")
            heading = _text(child.find(f"{_NS}heading"))
            child_suffix = suffix
            if _SUPPLEMENT_RE.match(eid):
                if _FINAL_TITLE_HEADING_RE.match(heading):
                    child_suffix = FINAL_TITLE
                else:
                    self.skipped.append(eid)
                    continue
            label = _clean(f"{_text(child.find(f'{_NS}num'))} {heading}")
            child_path = (*path, label) if label else path
            child_level = level_heading
            if name == "level" and heading:
                child_level = heading
            self.walk(child, child_path, child_level, child_suffix)

    def article(
        self,
        element: ET.Element,
        path: tuple[str, ...],
        level_heading: str,
        suffix: str,
    ) -> None:
        designations = _designations(element)
        if not designations:
            return
        if suffix:
            designations = [f"{value} {suffix}" for value in designations]
        heading = _text(element.find(f"{_NS}heading")) or level_heading
        for embedded in _cut_embedded_article(element):
            self.skipped.append(
                f"{element.get('eId', '')} (embedded art. {embedded})"
            )
        paragraphs = tuple(_article_paragraphs(element))
        if not paragraphs:
            self.repealed.extend(designations)
            return
        eid = element.get("eId", "")
        for designation in designations:
            if designation in self.seen:
                self.skipped.append(f"{eid} (duplicate {designation})")
                continue
            self.seen.add(designation)
            self.articles.append(
                ParsedArticle(
                    article=designation,
                    eid=eid,
                    heading=heading,
                    paragraphs=paragraphs,
                    section_path=path,
                )
            )


def _meta(root: ET.Element) -> tuple[str, str, str, str, str]:
    work = root.find(f".//{_NS}FRBRWork")
    expression = root.find(f".//{_NS}FRBRExpression")
    if work is None or expression is None:
        raise FedlexParseError("missing FRBRWork/FRBRExpression metadata")
    number = work.find(f"{_NS}FRBRnumber")
    sr = number.get("value", "") if number is not None else ""
    language = expression.find(f"{_NS}FRBRlanguage")
    lang = language.get("language", "") if language is not None else ""
    version_date = ""
    for date in expression.findall(f"{_NS}FRBRdate"):
        if date.get("name") == "jolux:dateApplicability":
            version_date = date.get("date", "")
    title = abbreviation = ""
    for name in work.findall(f"{_NS}FRBRname"):
        if name.get(_XML_LANG) == lang:
            title = _clean(name.get("value", ""))
            abbreviation = _clean(name.get("shortForm", ""))
    return sr, lang, version_date, title, abbreviation


def parse_act(document: bytes | str) -> ParsedAct:
    """Parse a Fedlex Akoma Ntoso document into articles.

    Raises
    ------
    FedlexParseError
        When the document is not well-formed XML or not an Akoma Ntoso act.
    """
    try:
        root = ET.fromstring(document)  # nosec B314 - official Fedlex XML
    except ET.ParseError as exc:
        raise FedlexParseError(f"invalid XML: {exc}") from exc
    if root.tag != f"{_NS}akomaNtoso":
        raise FedlexParseError(f"not an Akoma Ntoso document: {root.tag}")
    body = root.find(f".//{_NS}body")
    if body is None:
        raise FedlexParseError("Akoma Ntoso document without <body>")
    sr, lang, version_date, title, abbreviation = _meta(root)
    walker = _Walker()
    walker.walk(body, (), "", "")
    return ParsedAct(
        sr=sr,
        lang=lang,
        version_date=version_date,
        title=title,
        abbreviation=abbreviation,
        articles=tuple(walker.articles),
        repealed=tuple(walker.repealed),
        skipped=tuple(walker.skipped),
    )
