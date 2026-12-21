"""Find and download the consolidated text of an act on Fedlex.

Fedlex exposes its metadata as linked data (JOLux ontology) through a public
SPARQL endpoint, and the files themselves in a public filestore:

* the act (``jolux:ConsolidationAbstract``) is classified under its SR number
  (``jolux:classifiedByTaxonomyEntry/skos:notation``). An SR number can be
  shared by a repealed act and its successor (SR 312.0 is both the 1934 PPF
  and the 2007 CPP), so acts whose ``jolux:dateNoLongerInForce`` is on or
  before the reference date are excluded (an act whose repeal is still ahead
  is in force; its successor has no version applicable yet);
* each consolidated version (``jolux:Consolidation``) has a
  ``jolux:dateApplicability``. Versions are published ahead of their
  applicability date (the CPP already has a 2027 version), so the current
  version is the latest one applicable on the reference date;
* each version has one expression per language and, per expression, HTML and
  Akoma Ntoso XML manifestations whose file is ``jolux:isExemplifiedBy``.
  File names carry a revision suffix (``-xml-4.xml``), so they are always
  resolved through SPARQL, never built.

Not every act has an Akoma Ntoso file in every language: some versions have
no public file at all, others PDF files only.
:meth:`FedlexClient.published_formats` lists the file
formats of an act in force per language, so the import can tell an act Fedlex
does not publish in Akoma Ntoso from one it failed to read.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time

from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse

import requests

from .catalogue import LANGUAGES

__all__ = [
    "FILESTORE_HOST",
    "SPARQL_URL",
    "FedlexClient",
    "FedlexError",
    "FedlexManifestation",
    "PublishedFormats",
    "build_formats_query",
    "build_versions_query",
    "eli_order",
    "published_formats",
    "select_current",
]

logger = logging.getLogger(__name__)

SPARQL_URL = "https://fedlex.data.admin.ch/sparqlendpoint"
FILESTORE_HOST = "fedlex.data.admin.ch"
USER_AGENT = "literev-fedlex/0.12 (statute index)"

_LANGUAGE_CODES = {"fr": "FRA", "de": "DEU", "it": "ITA"}
_LANGUAGE_BY_CODE = {code: lang for lang, code in _LANGUAGE_CODES.items()}
_EU_LANGUAGE = "http://publications.europa.eu/resource/authority/language/"
_USER_FORMAT = "https://fedlex.data.admin.ch/vocabulary/user-format/"
_SR_RE = re.compile(r"\d+(?:\.\d+)*")
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class FedlexError(RuntimeError):
    """Fedlex could not be queried or a file could not be downloaded."""


@dataclass(frozen=True, slots=True)
class FedlexManifestation:
    """One downloadable file of a consolidated version of an act.

    ``act_uri`` is the act's ELI URI
    (``https://fedlex.data.admin.ch/eli/cc/2010/267``), ``version_date`` the
    version's applicability date and ``valid_until`` its last day of
    applicability (``YYYY-MM-DD``, empty when Fedlex has no end date yet);
    ``format`` is ``xml`` or ``html``.
    """

    sr: str
    lang: str
    act_uri: str
    version_date: str
    format: str
    url: str
    valid_until: str = ""

    @property
    def eli(self) -> str:
        """ELI path of the act (``eli/cc/2010/267``)."""
        return urlparse(self.act_uri).path.strip("/")


_ELI_NUMBER_RE = re.compile(r"\d+")


def eli_order(eli: str) -> tuple[int, ...]:
    """Sort key of an act's ELI (path or URI): later enactments sort higher.

    ``eli/cc/1979/1573_1573_1573`` (the Spatial Planning Act) sorts after
    ``eli/cc/1972/644_652_576``, and ``eli/cc/2000/10`` after
    ``eli/cc/2000/2``; the volume numbers of the old compilation
    (``eli/cc/24/233_245_233``) sort before every year. When two acts in
    force share an SR number with the same latest version, the one enacted
    last is the act Fedlex consolidates (a total revision keeps the SR
    number): the catalogue (:func:`lr_fedlex.acts_from_rows`) and the import
    (:func:`select_current`) both keep it.
    """
    path = urlparse(eli).path if "://" in eli else eli
    _, _, tail = path.partition("eli/cc/")
    return tuple(int(number) for number in _ELI_NUMBER_RE.findall(tail))


def build_versions_query(sr: str, on: dt.date) -> str:
    """SPARQL listing the files of every version applicable on ``on``.

    One row per (language, version, format), latest version first, for the
    in-force act classified under ``sr``, in French, German and Italian.
    """
    if not _SR_RE.fullmatch(sr):
        raise ValueError(f"invalid SR number: {sr!r}")
    languages = ", ".join(
        f"<{_EU_LANGUAGE}{code}>" for code in _LANGUAGE_CODES.values()
    )
    return f"""PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT ?act ?lang ?validFrom ?format (SAMPLE(?file) AS ?url)
       (SAMPLE(?validTo) AS ?validUntil) WHERE {{
  ?act a jolux:ConsolidationAbstract ;
       jolux:classifiedByTaxonomyEntry/skos:notation ?notation .
  FILTER(STR(?notation) = "{sr}")
  FILTER NOT EXISTS {{
    ?act jolux:dateNoLongerInForce ?repealed .
    FILTER(?repealed <= "{on.isoformat()}"^^xsd:date)
  }}
  ?consolidation jolux:isMemberOf ?act ;
                 jolux:dateApplicability ?validFrom ;
                 jolux:isRealizedBy ?expression .
  FILTER(?validFrom <= "{on.isoformat()}"^^xsd:date)
  OPTIONAL {{ ?consolidation jolux:dateEndApplicability ?validTo }}
  ?expression jolux:language ?language ;
              jolux:isEmbodiedBy ?manifestation .
  FILTER(?language IN ({languages}))
  ?manifestation jolux:userFormat ?userFormat ;
                 jolux:isExemplifiedBy ?file .
  FILTER(?userFormat IN (<{_USER_FORMAT}xml>, <{_USER_FORMAT}html>))
  BIND(STRAFTER(STR(?language), "/language/") AS ?lang)
  BIND(STRAFTER(STR(?userFormat), "/user-format/") AS ?format)
}}
GROUP BY ?act ?lang ?validFrom ?format
ORDER BY DESC(?validFrom) ?lang ?format
LIMIT 300
"""


@dataclass(frozen=True, slots=True)
class PublishedFormats:
    """The file formats Fedlex publishes of an act in force, per language.

    ``version_date`` is the applicability date of the act's latest version
    applicable on the reference date: ``""`` when Fedlex lists no version of
    an act in force under the SR number (repealed since the catalogue was
    built, or not applicable yet). ``formats`` maps each language that has a
    public file in some applicable version to the formats of those files
    (``xml`` is Akoma Ntoso; ``html``, ``pdf-a``, ...).
    """

    sr: str
    version_date: str = ""
    formats: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def found(self) -> bool:
        """Whether Fedlex lists a version of the act in force."""
        return bool(self.version_date)


def build_formats_query(sr: str, on: dt.date) -> str:
    """SPARQL listing the file formats of the versions applicable on ``on``.

    For the in-force act classified under ``sr`` (the act of
    :func:`build_versions_query`): one row per language (fr, de, it) and
    format of a public file (``jolux:isExemplifiedBy``) in any version
    applicable on ``on``, whatever the format, with ``?newest``, the latest
    applicability date. A version without such a file still gives a row (no
    language, no format), so an act in force always has a row: no row at all
    means Fedlex lists no version of an act in force under ``sr``.
    """
    if not _SR_RE.fullmatch(sr):
        raise ValueError(f"invalid SR number: {sr!r}")
    languages = ", ".join(
        f"<{_EU_LANGUAGE}{code}>" for code in _LANGUAGE_CODES.values()
    )
    return f"""PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT ?lang ?format (MAX(?validFrom) AS ?newest) WHERE {{
  ?act a jolux:ConsolidationAbstract ;
       jolux:classifiedByTaxonomyEntry/skos:notation ?notation .
  FILTER(STR(?notation) = "{sr}")
  FILTER NOT EXISTS {{
    ?act jolux:dateNoLongerInForce ?repealed .
    FILTER(?repealed <= "{on.isoformat()}"^^xsd:date)
  }}
  ?consolidation jolux:isMemberOf ?act ;
                 jolux:dateApplicability ?validFrom .
  FILTER(?validFrom <= "{on.isoformat()}"^^xsd:date)
  OPTIONAL {{
    ?consolidation jolux:isRealizedBy ?expression .
    ?expression jolux:language ?language ;
                jolux:isEmbodiedBy ?manifestation .
    FILTER(?language IN ({languages}))
    ?manifestation jolux:userFormat ?userFormat ;
                   jolux:isExemplifiedBy ?file .
  }}
  BIND(STRAFTER(STR(?language), "/language/") AS ?lang)
  BIND(STRAFTER(STR(?userFormat), "/user-format/") AS ?format)
}}
GROUP BY ?lang ?format
ORDER BY ?lang ?format
"""


def published_formats(sr: str, rows: list[dict[str, str]]) -> PublishedFormats:
    """:class:`PublishedFormats` from the rows of :func:`build_formats_query`.

    Every row's ``newest`` counts towards ``version_date``; rows without a
    format or in another language add no format.
    """
    newest = ""
    found: dict[str, set[str]] = {}
    for row in rows:
        newest = max(newest, row.get("newest", "")[:10])
        lang = _LANGUAGE_BY_CODE.get(row.get("lang", ""))
        file_format = row.get("format", "")
        if lang is not None and file_format:
            found.setdefault(lang, set()).add(file_format)
    return PublishedFormats(
        sr=sr,
        version_date=newest,
        formats={
            lang: tuple(sorted(found[lang]))
            for lang in LANGUAGES
            if lang in found
        },
    )


def _rows(payload: dict[str, Any]) -> list[dict[str, str]]:
    bindings = payload.get("results", {}).get("bindings", [])
    rows = []
    for binding in bindings:
        if isinstance(binding, dict):
            rows.append(
                {
                    key: str(value.get("value", ""))
                    for key, value in binding.items()
                    if isinstance(value, dict)
                }
            )
    return rows


def select_current(
    sr: str,
    rows: list[dict[str, str]],
    *,
    file_format: str = "xml",
) -> dict[str, FedlexManifestation]:
    """Latest version per language among SPARQL rows, for one format.

    Returns ``{lang: manifestation}`` for the languages that have a file in
    ``file_format``. When the latest version lacks a language (translations
    sometimes follow later), that language falls back to its latest
    available version; compare ``version_date`` across languages to spot it.
    Two acts in force under ``sr`` with a version of the same date: the one
    enacted last wins (:func:`eli_order`), whatever the row order.
    """
    best: dict[str, FedlexManifestation] = {}
    for row in rows:
        lang = _LANGUAGE_BY_CODE.get(row.get("lang", ""))
        if lang is None or row.get("format") != file_format:
            continue
        url = row.get("url", "")
        version_date = row.get("validFrom", "")[:10]
        if not url or not version_date:
            continue
        act_uri = row.get("act", "")
        current = best.get(lang)
        if (
            current is None
            or version_date > current.version_date
            or (
                version_date == current.version_date
                and eli_order(act_uri) > eli_order(current.act_uri)
            )
        ):
            best[lang] = FedlexManifestation(
                sr=sr,
                lang=lang,
                act_uri=act_uri,
                version_date=version_date,
                format=file_format,
                url=url,
                valid_until=row.get("validUntil", "")[:10],
            )
    return best


class FedlexClient:
    """Fedlex SPARQL and filestore client with timeouts and retries.

    Parameters
    ----------
    session
        ``requests`` session to use (one is created when omitted).
    sparql_url
        SPARQL endpoint.
    timeout
        Seconds per HTTP request.
    retries
        Attempts per request on network errors and 429/5xx responses.
    backoff
        Seconds before the first retry; doubled after each attempt.
    sleep
        Sleep function, replaceable in tests.
    """

    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        sparql_url: str = SPARQL_URL,
        timeout: float = 90.0,
        retries: int = 3,
        backoff: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.session = session or requests.Session()
        self.sparql_url = sparql_url
        self.timeout = timeout
        self.retries = max(1, retries)
        self.backoff = backoff
        self._sleep = sleep

    def _request(self, method: str, url: str, **kwargs: Any) -> bytes:
        headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
        delay = self.backoff
        last_error = ""
        for attempt in range(1, self.retries + 1):
            try:
                response = self.session.request(
                    method,
                    url,
                    headers=headers,
                    timeout=self.timeout,
                    **kwargs,
                )
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    return response.content
                last_error = f"HTTP {response.status_code}"
                if response.status_code not in _RETRY_STATUSES:
                    break
            if attempt < self.retries:
                logger.warning(
                    "Fedlex request failed (%s), retrying in %.0fs: %s",
                    last_error,
                    delay,
                    url,
                )
                self._sleep(delay)
                delay *= 2
        raise FedlexError(f"{method} {url} failed: {last_error}")

    def sparql(self, query: str) -> list[dict[str, str]]:
        """Run a SELECT query and return its rows as ``{variable: value}``."""
        content = self._request(
            "POST",
            self.sparql_url,
            data={"query": query},
            headers={"Accept": "application/sparql-results+json"},
        )
        try:
            payload = json.loads(content)
        except ValueError as exc:
            raise FedlexError(f"SPARQL answer is not JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise FedlexError("SPARQL answer is not a JSON object")
        return _rows(payload)

    def current_versions(
        self,
        sr: str,
        *,
        on: dt.date | None = None,
        file_format: str = "xml",
    ) -> dict[str, FedlexManifestation]:
        """Current consolidated version of act ``sr`` per language.

        ``on`` is the reference date (today by default). Only ``fr``, ``de``
        and ``it`` are considered.
        """
        rows = self.sparql(build_versions_query(sr, on or dt.date.today()))
        selected = select_current(sr, rows, file_format=file_format)
        return {lang: selected[lang] for lang in LANGUAGES if lang in selected}

    def current_files(
        self, sr: str, *, on: dt.date | None = None
    ) -> dict[str, dict[str, FedlexManifestation]]:
        """XML and HTML files of the current version of ``sr`` per language.

        ``{"fr": {"xml": ..., "html": ...}, ...}`` from a single SPARQL
        query; a format missing for a language is absent from its dict.
        """
        rows = self.sparql(build_versions_query(sr, on or dt.date.today()))
        files: dict[str, dict[str, FedlexManifestation]] = {}
        for file_format in ("xml", "html"):
            for lang, found in select_current(
                sr, rows, file_format=file_format
            ).items():
                files.setdefault(lang, {})[file_format] = found
        return {lang: files[lang] for lang in LANGUAGES if lang in files}

    def published_formats(
        self, sr: str, *, on: dt.date | None = None
    ) -> PublishedFormats:
        """File formats of act ``sr`` per language (:func:`build_formats_query`).

        Raises :class:`FedlexError` when the query fails: only an answer
        says what Fedlex does not publish.
        """
        rows = self.sparql(build_formats_query(sr, on or dt.date.today()))
        return published_formats(sr, rows)

    def download(self, url: str) -> bytes:
        """Download a file from the Fedlex filestore."""
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != FILESTORE_HOST:
            raise FedlexError(f"not a Fedlex filestore URL: {url}")
        content = self._request("GET", url)
        if not content:
            raise FedlexError(f"empty file: {url}")
        return content
