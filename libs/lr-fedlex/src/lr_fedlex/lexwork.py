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

The documents of the cantonal statute index (:data:`CANTONAL_INDEX_NAME`)
have the fields of ``fedlex_articles``; ``sr`` is the canton's code and the
act's systematic number (``BE 161.1``, :func:`cantonal_sr`), unique across
cantons and never an SR number of federal law. A cantonal act is
designated by that number or by its abbreviation followed by the canton
(``GSOG/BE``, ``LOJM/BE``, ``VRPG BE``; see :func:`lr_fedlex.split_canton`).
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import time

from dataclasses import dataclass
from typing import Any, Callable, Iterator, Mapping
from urllib.parse import quote, urlparse

import requests

from lr_contracts import StatuteParagraph

from .articles import article_sort_key, normalize_article
from .catalogue import LANGUAGES
from .geneva import split_canton
from .parser import ParsedArticle, article_text

__all__ = [
    "CANTONAL_INDEX_NAME",
    "LEXWORK_HOSTS",
    "CantonalAct",
    "CantonalActImport",
    "LexWorkClient",
    "LexWorkError",
    "LexWorkListing",
    "LexWorkNoArticle",
    "LexWorkNotFound",
    "LexWorkParseError",
    "cantonal_act_kind",
    "cantonal_article_document",
    "cantonal_designation",
    "cantonal_sr",
    "import_cantonal_act",
    "parse_lexwork_act",
    "parse_lexwork_index",
    "split_cantonal_sr",
]

logger = logging.getLogger(__name__)

#: Default name of the cantonal statute index (an alias over versioned
#: indexes, like ``fedlex_articles``).
CANTONAL_INDEX_NAME = "cantonal_articles"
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
USER_AGENT = "literev-lexwork/0.1 (statute index)"
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

_CANTONAL_SR_RE = re.compile(
    rf"^\s*(?P<canton>{'|'.join(sorted(LEXWORK_HOSTS))})\s+(?P<number>\S.*?)\s*$"
)
# A systematic number written as the act ("161.1/BE").
_SYSTEMATIC_RE = re.compile(r"\d+(?:\.\d+)*[a-z]?")
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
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
# What is left of a repealed article or paragraph: an ellipsis.
_REPEALED_RE = re.compile(r"^[\s.…*]*$")


class LexWorkError(RuntimeError):
    """A LexWork host could not be reached or answered with an error."""


class LexWorkNotFound(LexWorkError):
    """The host has no such act."""


class LexWorkParseError(ValueError):
    """The answer is not a LexWork act or listing."""


class LexWorkNoArticle(LexWorkParseError):
    """The act has no structured text with articles (a PDF-only act, a
    treaty written as running text)."""


def cantonal_sr(canton: str, number: str) -> str:
    """The ``sr`` of a cantonal act in the index: ``BE 161.1``."""
    return f"{canton.strip().upper()} {number.strip()}"


def split_cantonal_sr(value: str) -> tuple[str, str] | None:
    """``("BE", "161.1")`` for ``BE 161.1``; ``None`` for anything else."""
    match = _CANTONAL_SR_RE.match(value or "")
    if match is None:
        return None
    return match.group("canton"), match.group("number")


def cantonal_designation(designation: str) -> tuple[str, str, str] | None:
    """The act of a LexWork canton a designation names, or ``None``.

    ``(canton, number, "")`` for a systematic number (``BE 161.1``,
    ``161.1/BE``), ``(canton, "", abbreviation)`` for an abbreviation with
    the canton (``GSOG/BE``, ``LOJM BE``, ``VRPG (BE)``); ``None`` without
    the code of a LexWork canton.
    """
    located = split_cantonal_sr(designation)
    if located is not None:
        return located[0], located[1], ""
    base, canton = split_canton(designation)
    if not canton or canton not in LEXWORK_HOSTS or not base:
        return None
    if _SYSTEMATIC_RE.fullmatch(base):
        return canton, base, ""
    return canton, "", base


def cantonal_act_kind(title: str) -> str:
    """Kind of an act from its title, as for the federal index' ``act_kind``.

    ``core`` for the cantonal constitution, ``act`` for the laws (and
    introductory acts), ``ordinance`` for the ordinances and regulations,
    ``other`` for the rest (decrees, agreements, ...).
    """
    words = (title or "").strip().casefold()
    if words.startswith(("verfassung", "constitution", "costituzione")):
        return "core"
    if words.startswith(
        ("gesetz", "einführungsgesetz", "loi", "legge", "code", "kodex")
    ) or re.match(r"^\w*gesetz\b", words):
        return "act"
    if words.startswith(
        (
            "verordnung",
            "vollziehungsverordnung",
            "reglement",
            "règlement",
            "ordonnance",
            "regolamento",
            "ordinanza",
        )
    ) or re.match(r"^\w*verordnung\b", words):
        return "ordinance"
    return "other"


def _text(fragment: str) -> str:
    """Plain text of an HTML fragment, LexWork's change marks removed."""
    without = _CHANGE_MARK_RE.sub(" ", fragment or "")
    plain = html.unescape(_TAG_RE.sub(" ", without))
    plain = plain.replace("\u00a0", " ").replace("\u200b", "")
    return _SPACE_RE.sub(" ", plain).replace(" *", "").strip(" *")


def _label(raw: str) -> str:
    """``a`` for ``a)``, ``a.``, ``(a)``; ``1`` for ``1.``."""
    text = _text(raw)
    match = _LABEL_RE.match(text)
    return match.group(1).strip() if match else text


@dataclass(frozen=True, slots=True)
class LexWorkListing:
    """One act in force of a canton's listing."""

    number: str
    title: str
    structured: bool


def parse_lexwork_index(payload: Any) -> tuple[LexWorkListing, ...]:
    """The acts in force of a ``lightweight_index`` answer, by number.

    Raises
    ------
    LexWorkParseError
        When the answer is not a listing.
    """
    if not isinstance(payload, Mapping):
        raise LexWorkParseError("not a LexWork listing")
    acts: dict[str, LexWorkListing] = {}
    for entries in payload.values():
        if not isinstance(entries, list):
            raise LexWorkParseError("not a LexWork listing")
        for entry in entries:
            if not isinstance(entry, Mapping) or entry.get("abrogated"):
                continue
            number = str(entry.get("systematic_number") or "").strip()
            if not number:
                continue
            acts[number] = LexWorkListing(
                number=number,
                title=str(entry.get("title") or "").strip(),
                structured=entry.get("structured_document_id") is not None,
            )
    return tuple(acts[number] for number in sorted(acts))


@dataclass(frozen=True, slots=True)
class CantonalAct:
    """One cantonal act: canton, systematic number, titles, abbreviations.

    ``titles`` and ``abbreviations`` are ``(lang, value)`` pairs, one per
    language the canton publishes the act in.
    """

    canton: str
    number: str
    titles: tuple[tuple[str, str], ...]
    abbreviations: tuple[tuple[str, str], ...] = ()
    host: str = ""

    @property
    def sr(self) -> str:
        """``BE 161.1``: the act's ``sr`` in the index."""
        return cantonal_sr(self.canton, self.number)

    @property
    def languages(self) -> tuple[str, ...]:
        return tuple(lang for lang, _ in self.titles)

    def title(self, lang: str) -> str:
        """The title in ``lang``, else the first one."""
        titles = dict(self.titles)
        return titles.get(lang) or (self.titles[0][1] if self.titles else "")

    def abbreviation(self, lang: str) -> str:
        """The abbreviation in ``lang``, else the first one, else ``""``."""
        abbreviations = dict(self.abbreviations)
        if abbreviations.get(lang):
            return abbreviations[lang]
        return next((value for _, value in self.abbreviations if value), "")

    @property
    def all_abbreviations(self) -> tuple[str, ...]:
        """Every abbreviation, bare and with the canton (``GSOG``,
        ``GSOG/BE``), so an index lookup by either finds the act."""
        bare = dict.fromkeys(value for _, value in self.abbreviations if value)
        return (*bare, *(f"{value}/{self.canton}" for value in bare))

    @property
    def kind(self) -> str:
        return cantonal_act_kind(self.titles[0][1] if self.titles else "")

    def url(self, lang: str) -> str:
        """The act's page in ``lang`` (LexWork has no article anchors)."""
        return (
            f"https://{self.host}/app/{lang}/texts_of_law/"
            f"{quote(self.number, safe='.')}"
        )


@dataclass(frozen=True, slots=True)
class CantonalActImport:
    """One act read from LexWork: its entry, version, articles per
    language, the articles left out as repealed, and the index documents
    per language."""

    act: CantonalAct
    version_date: str
    valid_until: str
    articles: tuple[tuple[str, tuple[ParsedArticle, ...]], ...]
    repealed: tuple[str, ...]
    documents: tuple[tuple[str, tuple[dict[str, Any], ...]], ...] = ()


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
        if text and not _REPEALED_RE.match(text):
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
        if item and not _REPEALED_RE.match(item):
            letters.append(
                (_label(cell.group("number")) if cell else "", item)
            )
    if _REPEALED_RE.match(text) and not letters:
        return None
    return StatuteParagraph(
        number=_label(number.group("number")) if number else "",
        text="" if _REPEALED_RE.match(text) else text,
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
                    heading="" if _REPEALED_RE.match(heading) else heading,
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
    LexWorkParseError
        When the answer is not an act.
    LexWorkNoArticle
        When the act has no structured text, or no article in it.
    """
    law = payload.get("text_of_law") if isinstance(payload, Mapping) else None
    if not isinstance(law, Mapping):
        raise LexWorkParseError("not a LexWork act")
    number = str(law.get("systematic_number") or "").strip()
    version = law.get("selected_version")
    if not number or not isinstance(version, Mapping):
        raise LexWorkParseError("not a LexWork act")
    content = version.get("json_content")
    document = (
        content.get("document") if isinstance(content, Mapping) else None
    )
    root = document.get("content") if isinstance(document, Mapping) else None
    if not isinstance(document, Mapping) or not isinstance(root, Mapping):
        raise LexWorkNoArticle(f"{canton} {number}: no structured text")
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
        raise LexWorkNoArticle(f"{canton} {number}: no article")
    dates = str(version.get("version_dates_str") or "")
    return CantonalActImport(
        act=CantonalAct(
            canton=canton,
            number=number,
            titles=tuple(titles),
            abbreviations=tuple(abbreviations),
            host=host or LEXWORK_HOSTS.get(canton, ""),
        ),
        version_date=_iso(_SINCE_RE.search(dates)),
        valid_until=_iso(_UNTIL_RE.search(dates)),
        articles=tuple(per_language),
        repealed=tuple(repealed),
    )


def cantonal_act_entry(act: CantonalAct) -> str:
    """Fingerprint of what an act's documents copy from its entry, like
    :func:`lr_fedlex.act_entry`."""
    payload = json.dumps(
        [act.sr, act.titles, act.abbreviations, act.host], ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def cantonal_article_document(
    act: CantonalAct,
    lang: str,
    article: ParsedArticle,
    *,
    version_date: str,
    valid_until: str = "",
    version_articles: int = 0,
) -> dict[str, Any]:
    """The ``_source`` of one article of a cantonal act in ``lang``, with
    the fields of :func:`lr_fedlex.article_document`."""
    return {
        "sr": act.sr,
        "act_abbr": act.abbreviation(lang),
        "act_abbrs": list(act.all_abbreviations),
        "act_title": act.title(lang),
        "act_kind": act.kind,
        "lang": lang,
        "article": article.article,
        "article_sort": article_sort_key(article.article),
        "heading": article.heading,
        "heading_full": article.heading_full,
        "text": article_text(article.paragraphs),
        "paragraphs": [
            {
                "number": paragraph.number,
                "text": paragraph.text,
                "letters": [list(letter) for letter in paragraph.letters],
            }
            for paragraph in article.paragraphs
        ],
        "section_path": list(article.section_path),
        "url": act.url(lang),
        "version_date": version_date,
        "valid_until": valid_until,
        "version_articles": version_articles,
        "act_entry": cantonal_act_entry(act),
    }


class LexWorkClient:
    """Polite, sequential client of the LexWork hosts (:data:`LEXWORK_HOSTS`).

    Parameters are those of :class:`lr_fedlex.SilgeneveClient`: a
    ``requests`` session, the timeout, the attempts per request (network
    errors, 429 and 5xx answers are retried, ``backoff`` seconds before the
    first retry, doubled after each), ``delay`` seconds between two
    requests, and the sleep and clock, replaceable in tests.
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

    def get_json(self, url: str) -> Any:
        """One JSON answer of a LexWork host (``https`` only)."""
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in set(
            LEXWORK_HOSTS.values()
        ):
            raise LexWorkError(f"not a LexWork URL: {url}")
        delay = self.backoff
        last_error = ""
        for attempt in range(1, self.retries + 1):
            self._wait_turn()
            try:
                response = self.session.get(
                    url,
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": "application/json",
                    },
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise LexWorkParseError(f"not JSON: {url}") from exc
                if response.status_code == 404:
                    raise LexWorkNotFound(f"nothing at {url}")
                last_error = f"HTTP {response.status_code}"
                if response.status_code not in _RETRY_STATUSES:
                    break
            if attempt < self.retries:
                logger.warning(
                    "LexWork request failed (%s), retrying in %.0fs: %s",
                    last_error,
                    delay,
                    url,
                )
                self._sleep(delay)
                delay *= 2
        raise LexWorkError(f"{last_error}: {url}")

    def fetch_index(self, canton: str) -> tuple[LexWorkListing, ...]:
        """The acts in force of ``canton``."""
        host = LEXWORK_HOSTS[canton]
        return parse_lexwork_index(
            self.get_json(
                f"https://{host}/api/de/texts_of_law/lightweight_index"
                "?show_abrogated=false"
            )
        )

    def fetch_act(self, canton: str, number: str) -> Any:
        """The ``show_as_json`` answer of one act of ``canton``."""
        host = LEXWORK_HOSTS[canton]
        return self.get_json(
            f"https://{host}/api/de/texts_of_law/"
            f"{quote(number, safe='.')}/show_as_json"
        )


def import_cantonal_act(
    client: LexWorkClient, canton: str, number: str
) -> CantonalActImport:
    """Download, parse and build the index documents of one cantonal act.

    Raises
    ------
    LexWorkError
        When the act cannot be downloaded.
    LexWorkParseError
        When the answer cannot be read, is another act's, or has no article
        (:class:`LexWorkNoArticle`).
    """
    parsed = parse_lexwork_act(client.fetch_act(canton, number), canton)
    if parsed.act.number != number:
        raise LexWorkParseError(
            f"{canton} {number}: the answer is the act {parsed.act.number}"
        )
    documents = tuple(
        (
            lang,
            tuple(
                cantonal_article_document(
                    parsed.act,
                    lang,
                    article,
                    version_date=parsed.version_date,
                    valid_until=parsed.valid_until,
                    version_articles=len(articles),
                )
                for article in articles
            ),
        )
        for lang, articles in parsed.articles
    )
    return CantonalActImport(
        act=parsed.act,
        version_date=parsed.version_date,
        valid_until=parsed.valid_until,
        articles=parsed.articles,
        repealed=parsed.repealed,
        documents=documents,
    )
