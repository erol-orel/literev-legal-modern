"""Cantonal law outside Geneva: the acts in force of the other cantons.

The cantons publish their systematic collections on several platforms:
LexWork (19 cantons, :mod:`lr_fedlex.lexwork`), the BLV of Vaud
(:mod:`lr_fedlex.blv`), the RSN of Neuchâtel (:mod:`lr_fedlex.rsn`), ...
(:data:`CANTONAL_SOURCES`). Each platform is read by a *source*
(:class:`CantonalSource`): the list of a canton's acts in force, and one
act as articles per language (:class:`CantonalActImport`). Geneva has its
own index (``rsge_articles``, :mod:`lr_fedlex.silgeneve`).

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

from dataclasses import dataclass, replace
from typing import Any, Callable, Iterable, Protocol
from urllib.parse import urlparse

import requests

from .articles import article_sort_key
from .geneva import split_canton
from .parser import ParsedArticle, article_text

__all__ = [
    "CANTONAL_INDEX_NAME",
    "CANTONAL_SOURCES",
    "CantonalAct",
    "CantonalActImport",
    "CantonalClient",
    "CantonalListing",
    "CantonalNoArticle",
    "CantonalNotFound",
    "CantonalParseError",
    "CantonalSource",
    "CantonalSourceError",
    "cantonal_act_kind",
    "cantonal_article_document",
    "cantonal_designation",
    "cantonal_sr",
    "import_cantonal_act",
    "split_cantonal_sr",
]

logger = logging.getLogger(__name__)

#: Default name of the cantonal statute index (an alias over versioned
#: indexes, like ``fedlex_articles``).
CANTONAL_INDEX_NAME = "cantonal_articles"
#: The cantons of the cantonal index and the platform each publishes its
#: collection on (December 2026). Geneva has its own index.
CANTONAL_SOURCES: dict[str, str] = {
    **{
        canton: "lexwork"
        for canton in (
            "AG",
            "AI",
            "AR",
            "BE",
            "BL",
            "BS",
            "FR",
            "GL",
            "GR",
            "LU",
            "NW",
            "OW",
            "SG",
            "SH",
            "SO",
            "TG",
            "UR",
            "VS",
            "ZG",
        )
    },
    "VD": "blv",
    "NE": "rsn",
    "TI": "rl",
    "JU": "rsju",
    "ZH": "zhlex",
}
USER_AGENT = "literev-statutes/0.1 (statute index)"
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

_CANTONAL_SR_RE = re.compile(
    rf"^\s*(?P<canton>{'|'.join(sorted(CANTONAL_SOURCES))})\s+"
    r"(?P<number>\S.*?)\s*$"
)
# A systematic number written as the act ("161.1/BE").
_SYSTEMATIC_RE = re.compile(r"\d+(?:\.\d+)*[a-z]?")
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
#: What is left of a repealed article, paragraph or letter: an ellipsis, or
#: the word « abrogé » / « aufgehoben » / « abrogato ».
REPEALED_RE = re.compile(
    r"^[\s.…*]*(?:(?:abrog[ée]e?s?|aufgehoben|abrogat[oaie])[\s.…*]*)?$",
    re.IGNORECASE,
)


class CantonalSourceError(RuntimeError):
    """A canton's platform could not be reached or answered with an error."""


class CantonalNotFound(CantonalSourceError):
    """The platform has no such act."""


class CantonalParseError(ValueError):
    """The answer is not an act or a listing of the platform."""


class CantonalNoArticle(CantonalParseError):
    """The act has no text with articles (a PDF-only act, a treaty written
    as running text)."""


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
    """The act of a canton of the cantonal index a designation names, or
    ``None``.

    ``(canton, number, "")`` for a systematic number (``BE 161.1``,
    ``161.1/BE``), ``(canton, "", abbreviation)`` for an abbreviation with
    the canton (``GSOG/BE``, ``LOJM BE``, ``VRPG (BE)``); ``None`` without
    the code of such a canton.
    """
    located = split_cantonal_sr(designation)
    if located is not None:
        return located[0], located[1], ""
    base, canton = split_canton(designation)
    if not canton or canton not in CANTONAL_SOURCES or not base:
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
            "arrêté",
        )
    ) or re.match(r"^\w*verordnung\b", words):
        return "ordinance"
    return "other"


def plain_text(fragment: str) -> str:
    """Plain text of an HTML fragment: tags dropped, entities read, spaces
    (non-breaking and zero-width too) collapsed."""
    plain = html.unescape(_TAG_RE.sub(" ", fragment or ""))
    plain = plain.replace("\u00a0", " ").replace("\u200b", "")
    return _SPACE_RE.sub(" ", plain).strip()


@dataclass(frozen=True, slots=True)
class CantonalListing:
    """One act in force of a canton's listing.

    ``structured`` is false for an act published as a PDF only; ``key`` is
    what the platform needs besides the number to fetch the act (the BLV's
    act id).
    """

    number: str
    title: str
    structured: bool = True
    key: str = ""


@dataclass(frozen=True, slots=True)
class CantonalAct:
    """One cantonal act: canton, systematic number, titles, abbreviations.

    ``titles`` and ``abbreviations`` are ``(lang, value)`` pairs, one per
    language the canton publishes the act in; ``page`` is the address of
    the act on the canton's platform, ``{lang}`` standing for the language.
    """

    canton: str
    number: str
    titles: tuple[tuple[str, str], ...]
    abbreviations: tuple[tuple[str, str], ...] = ()
    page: str = ""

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
        """The act's page in ``lang`` (no article anchors)."""
        return self.page.replace("{lang}", lang)


@dataclass(frozen=True, slots=True)
class CantonalActImport:
    """One act read from a canton's platform: its entry, version, articles
    per language, the articles left out as repealed, and the index
    documents per language."""

    act: CantonalAct
    version_date: str
    valid_until: str
    articles: tuple[tuple[str, tuple[ParsedArticle, ...]], ...]
    repealed: tuple[str, ...]
    documents: tuple[tuple[str, tuple[dict[str, Any], ...]], ...] = ()


class CantonalSource(Protocol):
    """A platform publishing the collections of some cantons."""

    def fetch_index(self, canton: str) -> tuple[CantonalListing, ...]:
        """The acts in force of ``canton``."""
        ...

    def fetch_act(
        self, canton: str, entry: CantonalListing
    ) -> CantonalActImport:
        """One act, read (without its documents).

        Raises
        ------
        CantonalSourceError
            When it cannot be downloaded.
        CantonalParseError
            When it cannot be read (:class:`CantonalNoArticle`: it has no
            article).
        """
        ...


def cantonal_act_entry(act: CantonalAct) -> str:
    """Fingerprint of what an act's documents copy from its entry, like
    :func:`lr_fedlex.act_entry`."""
    payload = json.dumps(
        [act.sr, act.titles, act.abbreviations, act.page], ensure_ascii=False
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


def unique_articles(
    articles: Iterable[ParsedArticle],
) -> tuple[ParsedArticle, ...]:
    """The articles, the first of each designation kept (an act whose
    transitional provisions number their articles again)."""
    seen: dict[str, ParsedArticle] = {}
    for article in articles:
        seen.setdefault(article.article, article)
    return tuple(seen.values())


def import_cantonal_act(
    source: CantonalSource, canton: str, entry: CantonalListing
) -> CantonalActImport:
    """Download, parse and build the index documents of one cantonal act.

    Raises
    ------
    CantonalSourceError
        When the act cannot be downloaded.
    CantonalParseError
        When the answer cannot be read, is another act's, or has no article
        (:class:`CantonalNoArticle`).
    """
    parsed = source.fetch_act(canton, entry)
    if parsed.act.number != entry.number:
        raise CantonalParseError(
            f"{canton} {entry.number}: the answer is the act "
            f"{parsed.act.number}"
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
    return replace(parsed, documents=documents)


class CantonalClient:
    """Polite, sequential HTTP client of the cantons' platforms.

    Only ``https`` URLs of ``hosts`` are fetched. Parameters are those of
    :class:`lr_fedlex.SilgeneveClient`: a ``requests`` session, the timeout,
    the attempts per request (network errors, 429 and 5xx answers are
    retried, ``backoff`` seconds before the first retry, doubled after
    each), ``delay`` seconds between two requests, and the sleep and clock,
    replaceable in tests.
    """

    def __init__(
        self,
        hosts: Iterable[str],
        *,
        session: requests.Session | None = None,
        timeout: float = 60.0,
        retries: int = 3,
        backoff: float = 5.0,
        delay: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.hosts = frozenset(hosts)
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

    def get(self, url: str, *, accept: str = "*/*") -> requests.Response:
        """The ``200`` answer to ``url``.

        Raises
        ------
        CantonalNotFound
            On a 404.
        CantonalSourceError
            When the URL is not a platform's, or on any other failure once
            the attempts are spent.
        """
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in self.hosts:
            raise CantonalSourceError(f"not a cantonal platform's URL: {url}")
        delay = self.backoff
        last_error = ""
        for attempt in range(1, self.retries + 1):
            self._wait_turn()
            try:
                response = self.session.get(
                    url,
                    headers={"User-Agent": USER_AGENT, "Accept": accept},
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    return response
                if response.status_code == 404:
                    raise CantonalNotFound(f"nothing at {url}")
                last_error = f"HTTP {response.status_code}"
                if response.status_code not in _RETRY_STATUSES:
                    break
            if attempt < self.retries:
                logger.warning(
                    "Cantonal request failed (%s), retrying in %.0fs: %s",
                    last_error,
                    delay,
                    url,
                )
                self._sleep(delay)
                delay *= 2
        raise CantonalSourceError(f"{last_error}: {url}")

    def get_json(self, url: str) -> Any:
        """One JSON answer."""
        response = self.get(url, accept="application/json")
        try:
            return response.json()
        except ValueError as exc:
            raise CantonalParseError(f"not JSON: {url}") from exc

    def get_text(self, url: str, *, encoding: str = "") -> str:
        """One text answer (HTML), in ``encoding`` when given, else the
        one the server declares, else UTF-8."""
        response = self.get(url, accept="text/html,application/xhtml+xml")
        if encoding:
            return response.content.decode(encoding, errors="replace")
        declared = response.encoding
        if declared and declared.lower() != "iso-8859-1":
            return response.content.decode(declared, errors="replace")
        return response.content.decode("utf-8", errors="replace")
