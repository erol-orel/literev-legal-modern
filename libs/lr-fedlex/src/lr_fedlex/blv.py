"""Cantonal law of Vaud: the BLV (Base législative vaudoise).

Vaud publishes its systematic collection on ``prestations.vd.ch``
(:data:`BLV_HOST`), under ``/pub/blv-publication/``. Its API answers:

* ``api/recueil-systematique``: the nine volumes of the collection (their
  ``code``, ``1`` to ``9``) and their chapters, without the acts;
* ``api/recueil-systematique?code=<volume>``: the same tree, the volume's
  acts in it (``typeElement`` ``ACTE``: the systematic number in ``code``,
  the title in ``libelle`` — « CODE du 12.01.2010 de droit privé judiciaire
  vaudois (CDPJ; BLV 211.02) » — and the act's id in ``atelierId``); an act
  filed under several volumes appears in each (:func:`parse_blv_listing`);
* ``api/actes/CONSOLIDE?id=<act id>&cote=<number>``: the consolidated
  versions of one act (``versionType`` ``ACTUELLE``, ``PAST`` or
  ``FUTURE``, in force since ``versionDateMiseEnVigueur``, until
  ``nextDateMiseEnVigueur``, both ``dd.mm.yyyy``), each with the id of its
  text (``htmlId``, :func:`blv_current_version`);
* ``api/actes/<htmlId>/html``: the text of one version, an XHTML rendering
  of Akoma Ntoso: titles, chapters and sections, articles, alinéas and
  enumerations, footnote markers and the history of each article's
  amendments (:func:`parse_blv_act`).

Acts are published in French only. The acts become
:class:`lr_fedlex.CantonalActImport` (see :mod:`lr_fedlex.cantonal`), read
by :class:`BlvSource`.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Iterable, Iterator, Mapping
from urllib.parse import quote, urlencode

from lr_contracts import StatuteParagraph

from .articles import normalize_article
from .cantonal import (
    REPEALED_RE,
    CantonalAct,
    CantonalActImport,
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalParseError,
    unique_articles,
)
from .parser import ParsedArticle

__all__ = [
    "BLV_HOST",
    "BlvSource",
    "blv_current_version",
    "blv_page",
    "blv_volumes",
    "parse_blv_act",
    "parse_blv_listing",
]

#: The host of Vaud's collection.
BLV_HOST = "prestations.vd.ch"
_BASE = f"https://{BLV_HOST}/pub/blv-publication/"
_CANTON = "VD"
_LANG = "fr"

# The end of a listing title: « (CDPJ; BLV 211.02) » or « (BLV 142.11.1) ».
_LIBELLE_TAIL_RE = re.compile(
    r"\s*\((?:(?P<abbreviation>[^;()]+);\s*)?BLV\s+[^()]*\)\s*$"
)
# The kind of act in capitals that opens a title (« CODE », « ACCORD
# INTERCANTONAL »).
_KIND_RE = re.compile(
    r"^(?P<kind>[A-ZÀ-Ý][A-ZÀ-Ý'\u2019-]+(?:\s+[A-ZÀ-Ý'\u2019-]{2,})*)\b"
)
# An abbreviation closing the title (« sur les marchés publics (LMP-VD) »).
_TITLE_ABBREVIATION_RE = re.compile(
    r"\((?P<abbreviation>[^\s()]*[A-Z][^\s()]*)\)\s*$"
)
_DATE_RE = re.compile(r"^\s*(\d{2})\.(\d{2})\.(\d{4})\s*$")
_SPACE_RE = re.compile(r"\s+")
# A space left before a punctuation mark by a dropped footnote marker
# (« (CC) [A] , du Code »), and after an opening bracket.
_SPACE_BEFORE_RE = re.compile(r"\s+(?=[,)]|\.(?!\.))")
_SPACE_AFTER_RE = re.compile(r"(?<=\()\s+")
_LABEL_RE = re.compile(r"^\(?\s*([^()]*?)\s*[.)]?$")
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "wbr",
    }
)
_SKIPPED_TAGS = frozenset({"head", "script", "style"})
# Containers of articles that are not a level of the act's structure.
_NOT_STRUCTURE = frozenset(
    {
        "akn-article-container",
        "akn-heading-container",
        "akn-docNumber-container",
    }
)


@dataclass(slots=True)
class _Node:
    """One element of the parsed page: tag, classes, children (elements
    and text)."""

    tag: str
    classes: frozenset[str] = frozenset()
    level: int = 0
    children: list[_Node | str] = field(default_factory=list)

    def elements(self) -> Iterator[_Node]:
        return (child for child in self.children if isinstance(child, _Node))

    def find(self, cls: str) -> _Node | None:
        """The first element below with the class ``cls``, depth first."""
        for child in self.elements():
            if cls in child.classes:
                return child
            found = child.find(cls)
            if found is not None:
                return found
        return None

    def find_all(self, cls: str) -> Iterator[_Node]:
        """Every element below with the class ``cls`` (not inside one)."""
        for child in self.elements():
            if cls in child.classes:
                yield child
            else:
                yield from child.find_all(cls)


class _TreeBuilder(HTMLParser):
    """The page as a tree of :class:`_Node`; ``<head>``, scripts and
    styles left out."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root")
        self._stack: list[_Node] = [self.root]
        self._skipping = 0

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if self._skipping or tag in _SKIPPED_TAGS:
            if tag not in _VOID_TAGS:
                self._skipping += 1
            return
        classes = frozenset(
            " ".join(
                value or "" for name, value in attrs if name == "class"
            ).split()
        )
        level = next(
            (value or "" for name, value in attrs if name == "level"), ""
        )
        node = _Node(tag, classes, int(level) if level.isdigit() else 0)
        self._stack[-1].children.append(node)
        if tag not in _VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if self._skipping or tag in _SKIPPED_TAGS:
            return
        self._stack[-1].children.append(_Node(tag))

    def handle_endtag(self, tag: str) -> None:
        if self._skipping:
            if tag not in _VOID_TAGS:
                self._skipping -= 1
            return
        for depth in range(len(self._stack) - 1, 0, -1):
            if self._stack[depth].tag == tag:
                del self._stack[depth:]
                return

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self._stack[-1].children.append(data)


def _parse_html(page: str) -> _Node:
    builder = _TreeBuilder()
    builder.feed(page)
    builder.close()
    return builder.root


def _dropped(node: _Node) -> bool:
    """Whether an element is no text of the act: a footnote marker, the
    number of an amendment, the history of the amendments."""
    return bool(
        node.classes
        & {
            "akn-commentaire",
            "akn-modifiant-number",
            "akn-modifiants-container",
            "akn-collapsible-icon",
            "akn-image-name",
            "akn-image-src",
        }
    )


def _raw_text(node: _Node, skip: frozenset[str] = frozenset()) -> str:
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            parts.append(child)
        elif not _dropped(child) and not (child.classes & skip):
            parts.append(" ")
            parts.append(_raw_text(child, skip))
            parts.append(" ")
    return "".join(parts)


def _text(node: _Node | None, skip: frozenset[str] = frozenset()) -> str:
    """Plain text of an element, footnote markers and amendment notes
    left out, spaces collapsed."""
    if node is None:
        return ""
    plain = _raw_text(node, skip).replace("\u00a0", " ").replace("\u200b", "")
    plain = _SPACE_RE.sub(" ", plain).strip()
    return _SPACE_AFTER_RE.sub("", _SPACE_BEFORE_RE.sub("", plain))


def _label(raw: str) -> str:
    """``a`` for ``a)``, ``1`` for ``1.``."""
    match = _LABEL_RE.match(raw.strip())
    return match.group(1).strip() if match else raw.strip()


def _repealed(text: str) -> bool:
    return bool(REPEALED_RE.match(text))


def _iso(value: object) -> str:
    """``2024-03-01`` for ``01.03.2024``; ``""`` for anything else."""
    match = _DATE_RE.match(str(value or ""))
    if match is None:
        return ""
    day, month, year = match.groups()
    return f"{year}-{month}-{day}"


def _sentence_case(title: str) -> str:
    """« Code du 12.01.2010 ... » for « CODE du 12.01.2010 ... »."""
    match = _KIND_RE.match(title)
    if match is None:
        return title
    return match.group("kind").capitalize() + title[match.end() :]


def _split_libelle(libelle: str) -> tuple[str, str]:
    """Title and abbreviation of a listing's ``libelle``."""
    text = _SPACE_RE.sub(" ", libelle.replace("\u00a0", " ")).strip()
    match = _LIBELLE_TAIL_RE.search(text)
    if match is None:
        return _sentence_case(text), ""
    abbreviation = (match.group("abbreviation") or "").strip()
    return _sentence_case(text[: match.start()].strip()), abbreviation


def _acts(nodes: Iterable[Any]) -> Iterator[Mapping[str, Any]]:
    for node in nodes:
        if not isinstance(node, Mapping):
            continue
        if node.get("typeElement") == "ACTE":
            yield node
        children = node.get("children")
        if isinstance(children, list):
            yield from _acts(children)


def parse_blv_listing(
    volumes: Iterable[Any],
) -> tuple[CantonalListing, ...]:
    """The acts of the answers to ``api/recueil-systematique?code=<volume>``,
    one listing per systematic number, by number.

    Raises
    ------
    CantonalParseError
        When an answer is not a tree of the collection.
    """
    acts: dict[str, CantonalListing] = {}
    for payload in volumes:
        if not isinstance(payload, list):
            raise CantonalParseError("not a BLV listing")
        for node in _acts(payload):
            number = str(node.get("code") or "").strip()
            key = str(node.get("atelierId") or "").strip()
            if not number or number in acts:
                continue
            title, _ = _split_libelle(str(node.get("libelle") or ""))
            acts[number] = CantonalListing(
                number=number, title=title, structured=bool(key), key=key
            )
    return tuple(acts[number] for number in sorted(acts))


def blv_volumes(payload: Any) -> tuple[str, ...]:
    """The volume codes of the answer to ``api/recueil-systematique``."""
    if not isinstance(payload, list):
        raise CantonalParseError("not a BLV listing")
    return tuple(
        str(node.get("code"))
        for node in payload
        if isinstance(node, Mapping)
        and node.get("typeElement") == "VOLUME"
        and node.get("code")
    )


def blv_current_version(payload: Any) -> tuple[str, str, str]:
    """``(html id, version date, valid until)`` of the version in force
    among an act's consolidated versions; the dates in ISO form,
    ``valid_until`` empty when no later version is known.

    Raises
    ------
    CantonalParseError
        When the answer is not a list of versions.
    CantonalNoArticle
        When no version is in force (an act not yet in force).
    """
    if not isinstance(payload, list):
        raise CantonalParseError("not a list of BLV versions")
    for version in payload:
        if (
            isinstance(version, Mapping)
            and version.get("versionType") == "ACTUELLE"
            and version.get("htmlId")
        ):
            return (
                str(version["htmlId"]),
                _iso(version.get("versionDateMiseEnVigueur")),
                _iso(version.get("nextDateMiseEnVigueur")),
            )
    raise CantonalNoArticle("no version in force")


def _container_kind(node: _Node) -> str:
    """``article``, ``structure`` (a title, chapter, section, ...) or
    ``""`` for an element of the act's body."""
    if node.tag != "div":
        return ""
    if "akn-article-container" in node.classes:
        return "article"
    if any(
        cls.startswith("akn-") and cls.endswith("-container")
        for cls in node.classes - _NOT_STRUCTURE
    ):
        return "structure"
    return ""


def _heading(container: _Node, cls: str) -> str:
    text = _text(container.find(cls))
    return "" if _repealed(text) else text


def _structure_label(container: _Node) -> str:
    """« Chapitre I Autorités ... » for a structure container."""
    number = _text(container.find("akn-num"))
    heading = _heading(container, "akn-heading")
    return " ".join(part for part in (number, heading) if part)


def _point(row: _Node) -> tuple[str, str]:
    cells = list(row.find_all("akn-num"))
    label = _label(_text(cells[0])) if cells else ""
    return label, _text(row.find("akn-pointContent"))


def _letters(table: _Node) -> list[tuple[str, str]]:
    """The points of an enumeration; a point of a lower level is written
    inline in the point above it."""
    letters: list[tuple[str, str]] = []
    for row in table.find_all("akn-point"):
        label, text = _point(row)
        if not text or _repealed(text):
            continue
        if letters and row.level > 0:
            previous_label, previous = letters[-1]
            letters[-1] = (previous_label, f"{previous} {label}. {text}")
        else:
            letters.append((label, text))
    return letters


def _paragraphs(body: _Node) -> tuple[StatuteParagraph, ...]:
    """The alinéas of an article's body, each with the enumeration that
    follows it; repealed alinéas and points left out."""
    found: list[tuple[str, str, list[tuple[str, str]]]] = []
    for element in _body_elements(body):
        if "akn-alinea" in element.classes:
            number = _text(element.find("akn-sup-num"))
            text = _text(element, frozenset({"akn-sup-num"}))
            found.append((number, text, []))
        elif "akn-list" in element.classes:
            letters = _letters(element)
            if not found:
                found.append(("", "", []))
            found[-1][2].extend(letters)
        else:
            text = _text(element)
            if text:
                found.append(("", text, []))
    paragraphs: list[StatuteParagraph] = []
    for number, text, letters in found:
        if _repealed(text) and not letters:
            continue
        paragraphs.append(
            StatuteParagraph(
                number=number,
                text="" if _repealed(text) else text,
                letters=tuple(letters),
            )
        )
    return tuple(paragraphs)


def _body_elements(body: _Node) -> Iterator[_Node]:
    """The alinéas, enumerations and loose paragraphs of an article's
    body, in order."""
    for element in body.elements():
        if element.classes & {"akn-alinea", "akn-list"} or element.tag == "p":
            yield element
        elif element.tag in {"div", "span", "section"}:
            yield from _body_elements(element)


def _articles(
    elements: list[_Node], path: tuple[str, ...]
) -> Iterator[tuple[ParsedArticle | None, str]]:
    """``(article, number)`` for each article among ``elements`` and the
    structure below them, in order; ``article`` is ``None`` for a repealed
    one.

    A container (title, chapter, section, article) is followed by the
    ``div.collapse`` holding its content.
    """
    index = 0
    while index < len(elements):
        element = elements[index]
        kind = _container_kind(element)
        following = elements[index + 1] if index + 1 < len(elements) else None
        body = (
            following
            if following is not None
            and "collapse" in following.classes
            and not _container_kind(following)
            else None
        )
        index += 2 if body is not None and kind else 1
        if kind == "structure":
            label = _structure_label(element)
            if body is not None:
                yield from _articles(
                    list(body.elements()), (*path, label) if label else path
                )
        elif kind == "article":
            designation = normalize_article(_text(element.find("akn-num")))
            if not designation:
                continue
            paragraphs = _paragraphs(body) if body is not None else ()
            if not paragraphs:
                yield None, designation
                continue
            heading = _heading(element, "akn-heading")
            subheading = _heading(element, "akn-subheading")
            yield (
                ParsedArticle(
                    article=designation,
                    eid="",
                    heading=subheading or heading,
                    paragraphs=paragraphs,
                    section_path=path,
                    notes=(heading,) if subheading and heading else (),
                ),
                designation,
            )
        elif not element.classes & {"akn-preface", "akn-commentaires"}:
            yield from _articles(list(element.elements()), path)


def parse_blv_act(
    page: str,
    *,
    number: str,
    key: str = "",
    title_hint: str = "",
    version_date: str = "",
    valid_until: str = "",
) -> CantonalActImport:
    """Read the text of one version of a Vaud act (``api/actes/<id>/html``).

    ``number`` is the act's systematic number, ``key`` its id (for the
    page's address), ``title_hint`` the listing's title, used when the
    text has none; the dates are the version's, in ISO form. An article
    whose alinéas are all repealed (« ... », « Abrogé ») is left out and
    listed in ``repealed``. Footnote markers (``[A]``) and the history of
    amendments are not part of the text.

    Raises
    ------
    CantonalParseError
        When the page is another act's.
    CantonalNoArticle
        When it has no article.
    """
    root = _parse_html(page)
    document = next(
        (node for node in _walk(root) if node.tag == "akomantoso"), root
    )
    preface = document.find("akn-preface")
    written = _text(preface.find("akn-docNumber")) if preface else ""
    if written and written != number:
        raise CantonalParseError(f"VD {number}: the page is the act {written}")
    kind = _text(preface.find("akn-docType")) if preface else ""
    name = _text(preface.find("akn-docTitle")) if preface else ""
    abbreviation = (
        _text(preface.find("akn-docAbreviation")).strip("() ")
        if preface
        else ""
    )
    if not abbreviation:
        written_in_title = _TITLE_ABBREVIATION_RE.search(name)
        abbreviation = (
            written_in_title.group("abbreviation") if written_in_title else ""
        )
    title = (
        " ".join(part for part in (kind.capitalize(), name) if part)
        if name
        else title_hint
    )
    found = list(_articles(list(document.elements()), ()))
    articles = unique_articles(article for article, _ in found if article)
    if not articles:
        raise CantonalNoArticle(f"VD {number}: no article")
    repealed = dict.fromkeys(
        designation for article, designation in found if article is None
    )
    return CantonalActImport(
        act=CantonalAct(
            canton=_CANTON,
            number=number,
            titles=((_LANG, title or title_hint),),
            abbreviations=((_LANG, abbreviation),) if abbreviation else (),
            page=blv_page(number, key),
        ),
        version_date=version_date,
        valid_until=valid_until,
        articles=((_LANG, articles),),
        repealed=tuple(designation for designation in repealed),
    )


def _walk(node: _Node) -> Iterator[_Node]:
    for child in node.elements():
        yield child
        yield from _walk(child)


def blv_page(number: str, key: str) -> str:
    """The act's page on the BLV (French only, no ``{lang}``)."""
    address = f"{_BASE}actes/consolide/{quote(number, safe='.')}"
    return f"{address}?{urlencode({'id': key})}" if key else address


class BlvSource:
    """The acts of Vaud (:class:`lr_fedlex.CantonalSource`), read with
    ``client``."""

    def __init__(self, client: CantonalClient) -> None:
        self.client = client

    def fetch_index(self, canton: str) -> tuple[CantonalListing, ...]:
        """The acts in force of Vaud: one request per volume."""
        _check_canton(canton)
        volumes = blv_volumes(
            self.client.get_json(f"{_BASE}api/recueil-systematique")
        )
        return parse_blv_listing(
            self.client.get_json(
                f"{_BASE}api/recueil-systematique?"
                + urlencode({"code": volume})
            )
            for volume in volumes
        )

    def fetch_act(
        self, canton: str, entry: CantonalListing
    ) -> CantonalActImport:
        """The version in force of one act, read.

        Raises
        ------
        CantonalNoArticle
            When the act has no id, no version in force or no article.
        """
        _check_canton(canton)
        if not entry.key:
            raise CantonalNoArticle(f"VD {entry.number}: no act id")
        html_id, version_date, valid_until = blv_current_version(
            self.client.get_json(
                f"{_BASE}api/actes/CONSOLIDE?"
                + urlencode({"id": entry.key, "cote": entry.number})
            )
        )
        page = self.client.get_text(
            f"{_BASE}api/actes/{quote(html_id, safe='')}/html",
            encoding="utf-8",
        )
        return parse_blv_act(
            page,
            number=entry.number,
            key=entry.key,
            title_hint=entry.title,
            version_date=version_date,
            valid_until=valid_until,
        )


def _check_canton(canton: str) -> None:
    if canton != _CANTON:
        raise ValueError(f"the BLV publishes the acts of Vaud, not {canton}")
