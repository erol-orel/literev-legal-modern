"""Cantonal law published on LexWork: the acts in force of 19 cantons.

Nineteen cantons publish their systematic collection on LexWork, the
platform behind ``gesetzessammlungen.ag.ch`` (:data:`LEXWORK_HOSTS`). Each
host answers two JSON requests:

* ``/api/de/texts_of_law/lightweight_index?show_abrogated=false``: every
  act in force, by systematic category (:func:`parse_lexwork_index`); an
  act without ``structured_document_id`` is published as a PDF only and has
  no text to read;
* ``/api/de/texts_of_law/<number>/show_as_json``: one act, every language
  the canton publishes it in (German and French in Bern, Fribourg and
  Valais), as a tree of titles, articles, paragraphs and enumerations
  (:func:`parse_lexwork_act`).

The acts become :class:`lr_fedlex.CantonalActImport` (see
:mod:`lr_fedlex.cantonal`), read by :class:`LexWorkSource`.
"""

from __future__ import annotations

import re

from typing import Any, Iterator, Mapping
from urllib.parse import quote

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
    plain_text,
)
from .catalogue import LANGUAGES
from .parser import ParsedArticle

__all__ = [
    "LEXWORK_HOSTS",
    "LexWorkSource",
    "parse_lexwork_act",
    "parse_lexwork_index",
]

#: The cantons publishing on LexWork and their hosts (December 2026). The
#: other cantons publish PDFs (ZH, SZ, JU, TI), their own formats (VD, NE)
#: or silgeneve (GE, :mod:`lr_fedlex.silgeneve`).
LEXWORK_HOSTS: dict[str, str] = {
    "AG": "gesetzessammlungen.ag.ch",
    "AI": "ai.clex.ch",
    "AR": "ar.clex.ch",
    "BE": "www.belex.sites.be.ch",
    "BL": "bl.clex.ch",
    "BS": "www.gesetzessammlung.bs.ch",
    "FR": "bdlf.fr.ch",
    "GL": "gesetze.gl.ch",
    "GR": "www.gr-lex.gr.ch",
    "LU": "srl.lu.ch",
    "NW": "gesetze.nw.ch",
    "OW": "gdb.ow.ch",
    "SG": "www.gesetzessammlung.sg.ch",
    "SH": "rechtsbuch.sh.ch",
    "SO": "bgs.so.ch",
    "TG": "www.rechtsbuch.tg.ch",
    "UR": "rechtsbuch.ur.ch",
    "VS": "lex.vs.ch",
    "ZG": "bgs.zg.ch",
}
# The asterisk LexWork puts after a changed element (<strong>*</strong>).
_CHANGE_MARK_RE = re.compile(r"<strong>\s*\*\s*</strong>")
_NUMBER_SPAN_RE = re.compile(
    r"<span class=['\"]number['\"]>(?P<number>.*?)</span>", re.DOTALL
)
_NUMBER_CELL_RE = re.compile(
    r"<td class=['\"]number['\"]>(?P<number>.*?)</td>", re.DOTALL
)
_TITLE_TEXT_RE = re.compile(
    r"<span class=['\"]title_text['\"]>(?P<text>.*?)</span>", re.DOTALL
)
_HEADER_TITLE_RE = re.compile(
    r"<h1 class=['\"]title['\"]>(?P<text>.*?)</h1>", re.DOTALL
)
_HEADER_ABBREVIATION_RE = re.compile(
    r"<h2 class=['\"]abbreviation['\"]>(?P<text>.*?)</h2>", re.DOTALL
)
_LABEL_RE = re.compile(r"^\(?\s*([^()]*?)\s*[.)]?$")
# "in Kraft seit: 01.05.2026 bis: 31.12.2026" (the API in German).
_SINCE_RE = re.compile(r"seit:?\s*(\d{2})\.(\d{2})\.(\d{4})")
_UNTIL_RE = re.compile(r"bis:?\s*(\d{2})\.(\d{2})\.(\d{4})")


def _text(fragment: str) -> str:
    """Plain text of an HTML fragment, LexWork's change marks removed."""
    plain = plain_text(_CHANGE_MARK_RE.sub(" ", fragment or ""))
    return plain.replace(" *", "").strip(" *")


def _label(raw: str) -> str:
    """``a`` for ``a)``, ``a.``, ``(a)``; ``1`` for ``1.``."""
    text = _text(raw)
    match = _LABEL_RE.match(text)
    return match.group(1).strip() if match else text


def parse_lexwork_index(payload: Any) -> tuple[CantonalListing, ...]:
    """The acts in force of a ``lightweight_index`` answer, by number.

    Raises
    ------
    CantonalParseError
        When the answer is not a listing.
    """
    if not isinstance(payload, Mapping):
        raise CantonalParseError("not a LexWork listing")
    acts: dict[str, CantonalListing] = {}
    for entries in payload.values():
        if not isinstance(entries, list):
            raise CantonalParseError("not a LexWork listing")
        for entry in entries:
            if not isinstance(entry, Mapping) or entry.get("abrogated"):
                continue
            number = str(entry.get("systematic_number") or "").strip()
            if not number:
                continue
            acts[number] = CantonalListing(
                number=number,
                title=str(entry.get("title") or "").strip(),
                structured=entry.get("structured_document_id") is not None,
            )
    return tuple(acts[number] for number in sorted(acts))


def _iso(match: re.Match[str] | None) -> str:
    if match is None:
        return ""
    day, month, year = match.groups()
    return f"{year}-{month}-{day}"


def _children(node: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    children = node.get("children") or []
    return [child for child in children if isinstance(child, Mapping)]


def _html(node: Mapping[str, Any], lang: str) -> str:
    content = node.get("html_content")
    return str(content.get(lang) or "") if isinstance(content, Mapping) else ""


def _plain(node: Mapping[str, Any], key: str, lang: str) -> str:
    value = node.get(key)
    return (
        _text(str(value.get(lang) or "")) if isinstance(value, Mapping) else ""
    )


def _enumeration_text(node: Mapping[str, Any], lang: str) -> str:
    """An enumeration item's text, its own sub-items inline."""
    fragment = _NUMBER_CELL_RE.sub(" ", _html(node, lang), count=1)
    parts = [_text(fragment)]
    for child in _children(node):
        number = _NUMBER_CELL_RE.search(_html(child, lang))
        label = _label(number.group("number")) if number else ""
        text = _enumeration_text(child, lang)
        if text and not REPEALED_RE.match(text):
            parts.append(f"{label}. {text}" if label else text)
    return " ".join(part for part in parts if part)


def _paragraph(node: Mapping[str, Any], lang: str) -> StatuteParagraph | None:
    """One paragraph and its enumeration; ``None`` when repealed."""
    fragment = _html(node, lang)
    number = _NUMBER_SPAN_RE.search(fragment)
    text = _text(_NUMBER_SPAN_RE.sub(" ", fragment, count=1))
    letters: list[tuple[str, str]] = []
    for child in _children(node):
        cell = _NUMBER_CELL_RE.search(_html(child, lang))
        item = _enumeration_text(child, lang)
        if item and not REPEALED_RE.match(item):
            letters.append(
                (_label(cell.group("number")) if cell else "", item)
            )
    if REPEALED_RE.match(text) and not letters:
        return None
    return StatuteParagraph(
        number=_label(number.group("number")) if number else "",
        text="" if REPEALED_RE.match(text) else text,
        letters=tuple(letters),
    )


def _articles(
    node: Mapping[str, Any], lang: str, path: tuple[str, ...]
) -> Iterator[tuple[ParsedArticle | None, str]]:
    """``(article, number)`` for each article under ``node``, in order;
    ``article`` is ``None`` for a repealed one."""
    for child in _children(node):
        kind = child.get("type")
        if kind == "title":
            number = _plain(child, "number", lang)
            heading = _plain(child, "text", lang)
            label = " ".join(part for part in (number, heading) if part)
            yield from _articles(
                child, lang, (*path, label) if label else path
            )
        elif kind == "article":
            written = _plain(child, "number", lang).replace("§", " ")
            designation = normalize_article(written) or ""
            if not designation:
                continue
            heading = _plain(child, "text", lang)
            if not heading:
                title = _TITLE_TEXT_RE.search(_html(child, lang))
                heading = _text(title.group("text")) if title else ""
            paragraphs = tuple(
                paragraph
                for paragraph in (
                    _paragraph(grandchild, lang)
                    for grandchild in _children(child)
                    if grandchild.get("type") == "paragraph"
                )
                if paragraph is not None
            )
            if not paragraphs:
                yield None, designation
                continue
            yield (
                ParsedArticle(
                    article=designation,
                    eid="",
                    heading="" if REPEALED_RE.match(heading) else heading,
                    paragraphs=paragraphs,
                    section_path=path,
                ),
                designation,
            )


def _header(document: Mapping[str, Any], lang: str) -> tuple[str, str]:
    """Title and abbreviation in ``lang`` from the document header."""
    header = document.get("header")
    fragment = (
        str(header.get(lang) or "") if isinstance(header, Mapping) else ""
    )
    title = _HEADER_TITLE_RE.search(fragment)
    abbreviation = _HEADER_ABBREVIATION_RE.search(fragment)
    return (
        _text(title.group("text")) if title else "",
        _text(abbreviation.group("text")).strip("() ") if abbreviation else "",
    )


def _short_abbreviation(value: str) -> str:
    """The abbreviation of a short title and abbreviation (Lucerne's
    « Justizgesetz, JusG »: ``JusG``)."""
    return value.rsplit(",", 1)[-1].strip()


def parse_lexwork_act(
    payload: Any, canton: str, host: str = ""
) -> CantonalActImport:
    """Read one ``show_as_json`` answer of the canton ``canton``.

    Every language the act is published in among the indexed ones (fr, de,
    it) is read. An article whose paragraphs are all repealed (« … ») is
    left out and listed in ``repealed``.

    Raises
    ------
    CantonalParseError
        When the answer is not an act.
    CantonalNoArticle
        When the act has no structured text, or no article in it.
    """
    law = payload.get("text_of_law") if isinstance(payload, Mapping) else None
    if not isinstance(law, Mapping):
        raise CantonalParseError("not a LexWork act")
    number = str(law.get("systematic_number") or "").strip()
    version = law.get("selected_version")
    if not number or not isinstance(version, Mapping):
        raise CantonalParseError("not a LexWork act")
    content = version.get("json_content")
    document = (
        content.get("document") if isinstance(content, Mapping) else None
    )
    root = document.get("content") if isinstance(document, Mapping) else None
    if not isinstance(document, Mapping) or not isinstance(root, Mapping):
        raise CantonalNoArticle(f"{canton} {number}: no structured text")
    published = [
        str(entry.get("language", {}).get("iso639_1_code") or "")
        for entry in version.get("available_languages") or []
        if isinstance(entry, Mapping)
    ]
    languages = [lang for lang in published if lang in LANGUAGES] or [
        lang for lang in LANGUAGES if _header(document, lang)[0]
    ]
    titles: list[tuple[str, str]] = []
    abbreviations: list[tuple[str, str]] = []
    per_language: list[tuple[str, tuple[ParsedArticle, ...]]] = []
    repealed: dict[str, None] = {}
    for lang in languages:
        found = list(_articles(root, lang, ()))
        articles = tuple(article for article, _ in found if article)
        if not articles:
            continue
        repealed.update(
            dict.fromkeys(number for article, number in found if not article)
        )
        title, abbreviation = _header(document, lang)
        if lang == "de" or not title:
            title = title or str(law.get("title") or "").strip()
            abbreviation = (
                abbreviation or str(law.get("abbreviation") or "").strip()
            )
        titles.append((lang, title))
        abbreviations.append((lang, _short_abbreviation(abbreviation)))
        per_language.append((lang, articles))
    if not per_language:
        raise CantonalNoArticle(f"{canton} {number}: no article")
    dates = str(version.get("version_dates_str") or "")
    return CantonalActImport(
        act=CantonalAct(
            canton=canton,
            number=number,
            titles=tuple(titles),
            abbreviations=tuple(abbreviations),
            page=lexwork_page(host or LEXWORK_HOSTS.get(canton, ""), number),
        ),
        version_date=_iso(_SINCE_RE.search(dates)),
        valid_until=_iso(_UNTIL_RE.search(dates)),
        articles=tuple(per_language),
        repealed=tuple(repealed),
    )


def lexwork_page(host: str, number: str) -> str:
    """The act's page on its LexWork host, ``{lang}`` for the language."""
    return (
        f"https://{host}/app/{{lang}}/texts_of_law/{quote(number, safe='.')}"
    )


class LexWorkSource:
    """The acts of the cantons publishing on LexWork
    (:class:`lr_fedlex.CantonalSource`), read with ``client``."""

    def __init__(self, client: CantonalClient) -> None:
        self.client = client

    def fetch_index(self, canton: str) -> tuple[CantonalListing, ...]:
        """The acts in force of ``canton``."""
        host = LEXWORK_HOSTS[canton]
        return parse_lexwork_index(
            self.client.get_json(
                f"https://{host}/api/de/texts_of_law/lightweight_index"
                "?show_abrogated=false"
            )
        )

    def fetch_act(
        self, canton: str, entry: CantonalListing
    ) -> CantonalActImport:
        """One act of ``canton`` (``show_as_json``), read."""
        host = LEXWORK_HOSTS[canton]
        return parse_lexwork_act(
            self.client.get_json(
                f"https://{host}/api/de/texts_of_law/"
                f"{quote(entry.number, safe='.')}/show_as_json"
            ),
            canton,
        )
