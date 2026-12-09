"""List the federal acts in force from Fedlex for the generated catalogue.

:func:`build_catalogue` runs :func:`list_acts`, checks the list (against
the catalogue in use too, :func:`catalogue_problems`) and renders it with
:func:`catalogue_json`; :func:`write_catalogue_file` replaces a catalogue
file atomically. :func:`latest_versions` gives the date of each act's
latest applicable version, which the daily ``import_fedlex --stale``
compares with the indexed versions. The app's ``manage.py build_fedlex_catalogue``
writes the file the running processes read
(:func:`lr_fedlex.use_catalogue_file`); ``scripts/build_fedlex_catalogue.py``
does the same outside Django (by default into the packaged
``catalogue_acts.json``).

An act is listed when it is in force on the reference date, by the same rules
as the import (:func:`lr_fedlex.build_versions_query`): a
``jolux:ConsolidationAbstract`` classified in the internal Classified
Compilation (SR numbers ``1`` to ``9``; treaties, under ``0.``, are not
listed), not repealed on that date (no ``jolux:dateNoLongerInForce`` on or
before it: an act whose repeal is still ahead is listed), with a consolidated
version applicable on that date. When an act is totally revised under the
same SR number, the old act is listed until its repeal date and the new one
from then on: the new act has no version applicable before. The cantonal constitutions the Confederation
guarantees (SR ``131.2``) are left out: they are cantonal law.

For each act the list keeps, per language, the title of the act
(``jolux:title`` of its expression, without the enactment date and the
trailing parenthesis that repeats the short title) and its abbreviation
(``jolux:titleShort`` when it is an abbreviation, else the abbreviation at
the end of that parenthesis: ``(Loi sur l'assurance-chômage, LACI)``), and
its kind read from the title (:func:`act_kind`).
"""

from __future__ import annotations

import collections
import datetime as dt
import hashlib
import json
import os
import re
import tempfile

from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Protocol, Sequence

from .catalogue import (
    CATALOGUE,
    LANGUAGES,
    ActCatalogue,
    FedlexAct,
    act_from_record,
    act_record,
    normalize_act_key,
)
from .client import SPARQL_URL

__all__ = [
    "EXCLUDED_SR_PREFIXES",
    "FINE_SR_PREFIXES",
    "INVENTORY_PAGE",
    "MAX_DROP_SHARE",
    "MIN_ACTS",
    "SR_PREFIXES",
    "VERSION_PREFIXES",
    "CatalogueBuild",
    "CatalogueRefusal",
    "act_kind",
    "acts_from_rows",
    "build_catalogue",
    "build_inventory_query",
    "build_latest_versions_query",
    "catalogue_json",
    "catalogue_problems",
    "catalogue_summary",
    "clean_title",
    "latest_versions",
    "list_acts",
    "short_form",
    "write_catalogue_file",
]

#: First digits of the internal Classified Compilation, one query each.
SR_PREFIXES: tuple[str, ...] = tuple("123456789")
#: First two digits of the SR number (``10`` to ``99``), one query each: for
#: an endpoint that times out on the larger queries of :data:`SR_PREFIXES`.
FINE_SR_PREFIXES: tuple[str, ...] = tuple(
    f"{first}{second}" for first in SR_PREFIXES for second in "0123456789"
)
#: Fewest acts a catalogue build accepts: a failing or truncated query must
#: not drop acts from the catalogue (about 5,000 acts are in force).
MIN_ACTS = 1000
#: First digits of every SR number, treaties (``0.``) included: one query
#: each for :func:`latest_versions`.
VERSION_PREFIXES: tuple[str, ...] = tuple("0123456789")
#: SR numbers left out: the cantonal constitutions (131.211 Zurich, ...).
EXCLUDED_SR_PREFIXES: tuple[str, ...] = ("131.2",)
#: Rows asked per SPARQL request (``LIMIT``/``OFFSET``): an endpoint that
#: caps its answers silently (Virtuoso's default is 10,000 rows) never cuts
#: a page short.
INVENTORY_PAGE = 2000
#: Pages read per SR prefix before giving up (an endpoint ignoring OFFSET).
_MAX_PAGES = 100
#: Largest share of acts a build may lose against the catalogue in use, in
#: total or under one first digit of the SR number, unless forced.
MAX_DROP_SHARE = 0.10
#: Acts under one first digit below which its count is not compared.
_MIN_COMPARED = 20

_LANGUAGE_CODES = {"fr": "FRA", "de": "DEU", "it": "ITA"}
_LANGUAGE_BY_CODE = {code: lang for lang, code in _LANGUAGE_CODES.items()}
_EU_LANGUAGE = "http://publications.europa.eu/resource/authority/language/"
_ELI_PREFIX = "https://fedlex.data.admin.ch/"
_SR_RE = re.compile(r"\d+(?:\.\d+)*")
_PREFIX_RE = re.compile(r"\d+(?:\.\d+)*\.?")

_MONTHS = {
    "fr": (
        "janvier|février|fevrier|mars|avril|mai|juin|juillet|août|aout|"
        "septembre|octobre|novembre|décembre|decembre"
    ),
    "de": (
        "Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|"
        "Oktober|November|Dezember"
    ),
    "it": (
        "gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|"
        "settembre|ottobre|novembre|dicembre"
    ),
}
# "du 1er octobre 2010", "vom 5. Oktober 2007", "del 1° ottobre 2010",
# "dell'11 aprile 1889": the enactment date of the title.
_DATE_RE = re.compile(
    r"\s+(?:"
    rf"du\s+(?:1er|\d{{1,2}})\s+(?:{_MONTHS['fr']})"
    rf"|vom\s+\d{{1,2}}\.\s*(?:{_MONTHS['de']})"
    rf"|(?:del|dell['\u2019])\s*(?:1°|1o|\d{{1,2}})\s+(?:{_MONTHS['it']})"
    r")\s+\d{4}(?=[\s,;)]|$)",
    re.IGNORECASE,
)
_TRAILING_PARENTHESIS_RE = re.compile(r"\s*\(([^()]*)\)\s*$")
_SPACES_RE = re.compile(r"\s+")

_DEPARTMENTAL_FR = re.compile(
    r"^(?:ordonnance|règlement)\s+"
    r"(?:du\s+|de\s+la\s+|de\s+l['\u2019]\s*|des\s+)"
    r"(?!assembl[ée]e\s+f[ée]d[ée]rale|conseil\s+f[ée]d[ée]ral)",
    re.IGNORECASE,
)
_DEPARTMENTAL_IT = re.compile(
    r"^(?:ordinanza|regolamento)\s+"
    r"(?:del\s+|della\s+|delle\s+|dell['\u2019]\s*|dei\s+|degli\s+)"
    r"(?!assemblea\s+federale|consiglio\s+federale)",
    re.IGNORECASE,
)
_DEPARTMENTAL_DE = re.compile(
    r"^\S*verordnung(?:\s+\d+)?\s+(?:des|der)\s+"
    r"(?!Bundesversammlung|Bundesrates)",
    re.IGNORECASE,
)


# First words of federal acts and codes: Bundesgesetz, Zollgesetz,
# Zivilgesetzbuch, Strafprozessordnung, Obligationenrecht, Militärstrafprozess.
_ACT_WORD_ENDINGS = (
    "gesetz",
    "gesetzbuch",
    "ordnung",
    "recht",
    "verfassung",
    "prozess",
)


class SparqlClient(Protocol):
    """What :func:`list_acts` needs from :class:`lr_fedlex.FedlexClient`."""

    def sparql(self, query: str) -> list[dict[str, str]]: ...


def build_inventory_query(
    prefix: str, on: dt.date, *, limit: int = 0, offset: int = 0
) -> str:
    """SPARQL listing the acts in force on ``on`` whose SR starts with
    ``prefix``, one row per (act, language, title, short title).

    ``current`` is the applicability date of the act's latest version
    applicable on ``on``; it picks one act when two acts in force share an
    SR number. ``limit`` and ``offset`` page the rows, in a stable order
    (``limit=0``: all of them).
    """
    if not _PREFIX_RE.fullmatch(prefix) or prefix.startswith("0"):
        raise ValueError(f"invalid SR prefix: {prefix!r}")
    if limit < 0 or offset < 0:
        raise ValueError("limit and offset must not be negative")
    page = f"LIMIT {limit} OFFSET {offset}\n" if limit else ""
    languages = ", ".join(
        f"<{_EU_LANGUAGE}{code}>" for code in _LANGUAGE_CODES.values()
    )
    return f"""PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT ?act ?sr ?current ?lang ?title ?titleShort WHERE {{
  {{
    SELECT ?act ?sr (MAX(?validFrom) AS ?current) WHERE {{
      ?act a jolux:ConsolidationAbstract ;
           jolux:classifiedByTaxonomyEntry/skos:notation ?notation .
      BIND(STR(?notation) AS ?sr)
      FILTER(STRSTARTS(?sr, "{prefix}"))
      FILTER NOT EXISTS {{
        ?act jolux:dateNoLongerInForce ?repealed .
        FILTER(?repealed <= "{on.isoformat()}"^^xsd:date)
      }}
      ?consolidation jolux:isMemberOf ?act ;
                     jolux:dateApplicability ?validFrom .
      FILTER(?validFrom <= "{on.isoformat()}"^^xsd:date)
    }}
    GROUP BY ?act ?sr
  }}
  ?act jolux:isRealizedBy ?expression .
  ?expression jolux:language ?language ;
              jolux:title ?title .
  FILTER(?language IN ({languages}))
  OPTIONAL {{ ?expression jolux:titleShort ?titleShort }}
  BIND(STRAFTER(STR(?language), "/language/") AS ?lang)
}}
ORDER BY ?sr ?act ?lang ?title ?titleShort
{page}"""


def build_latest_versions_query(
    prefix: str, on: dt.date, *, limit: int = 0, offset: int = 0
) -> str:
    """SPARQL giving, per SR number starting with ``prefix`` (treaties
    included), the applicability date of the latest consolidated version
    applicable on ``on`` of the act in force under it (``?latest``): the
    version :func:`lr_fedlex.build_versions_query` makes current.
    ``limit`` and ``offset`` page the rows by SR number (``limit=0``: all
    of them).
    """
    if not _PREFIX_RE.fullmatch(prefix):
        raise ValueError(f"invalid SR prefix: {prefix!r}")
    if limit < 0 or offset < 0:
        raise ValueError("limit and offset must not be negative")
    page = f"LIMIT {limit} OFFSET {offset}\n" if limit else ""
    return f"""PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT ?sr (MAX(?validFrom) AS ?latest) WHERE {{
  ?act a jolux:ConsolidationAbstract ;
       jolux:classifiedByTaxonomyEntry/skos:notation ?notation .
  BIND(STR(?notation) AS ?sr)
  FILTER(STRSTARTS(?sr, "{prefix}"))
  FILTER NOT EXISTS {{
    ?act jolux:dateNoLongerInForce ?repealed .
    FILTER(?repealed <= "{on.isoformat()}"^^xsd:date)
  }}
  ?consolidation jolux:isMemberOf ?act ;
                 jolux:dateApplicability ?validFrom .
  FILTER(?validFrom <= "{on.isoformat()}"^^xsd:date)
}}
GROUP BY ?sr
ORDER BY ?sr
{page}"""


def latest_versions(
    client: SparqlClient,
    *,
    on: dt.date | None = None,
    prefixes: Iterable[str] = VERSION_PREFIXES,
) -> dict[str, str]:
    """Date of the latest version applicable on ``on`` of every act.

    Parameters
    ----------
    client : SparqlClient
        A :class:`lr_fedlex.FedlexClient`.
    on : datetime.date, optional
        Reference date, today by default.
    prefixes : Iterable[str]
        SR prefixes, one query each, read in pages of
        :data:`INVENTORY_PAGE` rows.

    Returns
    -------
    dict[str, str]
        ``{sr: "YYYY-MM-DD"}``. An indexed version older than its act's date
        here is no longer current, even when Fedlex gave it no end date.

    Raises
    ------
    lr_fedlex.FedlexError
        When a query fails.
    ValueError
        When a prefix still has rows after the last page read.
    """
    day = on or dt.date.today()
    latest: dict[str, str] = {}
    for prefix in prefixes:
        for page in range(_MAX_PAGES):
            batch = client.sparql(
                build_latest_versions_query(
                    prefix,
                    day,
                    limit=INVENTORY_PAGE,
                    offset=page * INVENTORY_PAGE,
                )
            )
            for row in batch:
                sr = row.get("sr", "").strip()
                date = row.get("latest", "")[:10]
                if _SR_RE.fullmatch(sr) and date > latest.get(sr, ""):
                    latest[sr] = date
            if len(batch) < INVENTORY_PAGE:
                break
        else:
            raise ValueError(
                f"SR {prefix}*: still rows after {_MAX_PAGES} pages of "
                f"{INVENTORY_PAGE}; does the endpoint ignore OFFSET?"
            )
    return latest


def _normalize_spaces(text: str) -> str:
    # \s matches no-break spaces too.
    return _SPACES_RE.sub(" ", text).strip()


def clean_title(title: str) -> str:
    """Title without its enactment date and trailing short-title parenthesis.

    ``Loi fédérale du 25 juin 1982 sur l'assurance-chômage obligatoire et
    l'indemnité en cas d'insolvabilité (Loi sur l'assurance-chômage, LACI)``
    becomes ``Loi fédérale sur l'assurance-chômage obligatoire et
    l'indemnité en cas d'insolvabilité``; ``Code civil suisse du 10 décembre
    1907`` becomes ``Code civil suisse``.
    """
    text = _normalize_spaces(title)
    without = _TRAILING_PARENTHESIS_RE.sub("", text)
    text = without or text
    text = _DATE_RE.sub("", text, count=1)
    return text.strip(" ,;")


def _looks_like_abbreviation(text: str) -> bool:
    """``LACI``, ``OLT 1``, ``nLPD``, ``CO2-Gesetz``; not a short title such
    as ``Loi sur l'asile`` or ``Ordonnance sur les chiens``."""
    words = text.split()
    return (
        2 <= len(text) <= 20
        and len(words) <= 3
        and sum(1 for char in text if char.isupper()) >= 2
        and not any(len(word) > 4 and word.islower() for word in words)
    )


def short_form(title_short: str, title: str) -> str:
    """The act's abbreviation in one language, or ``""``.

    ``title_short`` (``jolux:titleShort``) when it is an abbreviation, else
    the last part of the title's trailing parenthesis when that part is one:
    ``... (Loi sur l'assurance-chômage, LACI)`` gives ``LACI``.
    """
    candidate = _normalize_spaces(title_short)
    if _looks_like_abbreviation(candidate):
        return candidate
    parenthesis = _TRAILING_PARENTHESIS_RE.search(_normalize_spaces(title))
    if parenthesis is not None:
        last = parenthesis.group(1).split(",")[-1].strip()
        if _looks_like_abbreviation(last):
            return last
    return ""


def _kind_de(title: str) -> str:
    first = title.split(" ", 1)[0].casefold()
    if first.endswith("verordnung"):
        return "departmental" if _DEPARTMENTAL_DE.match(title) else "ordinance"
    words = [
        word.casefold()
        for word in title.split()
        if not word.casefold().startswith("schweizerisch")
    ]
    head = words[0] if words else ""
    if head.endswith(_ACT_WORD_ENDINGS):
        return "act"
    return "other"


def _kind_fr(title: str) -> str:
    lowered = title.casefold()
    if lowered.startswith("ordonnance"):
        return "departmental" if _DEPARTMENTAL_FR.match(title) else "ordinance"
    if lowered.startswith(("loi", "code", "constitution")):
        return "act"
    return "other"


def _kind_it(title: str) -> str:
    lowered = title.casefold()
    if lowered.startswith("ordinanza"):
        return "departmental" if _DEPARTMENTAL_IT.match(title) else "ordinance"
    if lowered.startswith(("legge", "codice", "costituzione")):
        return "act"
    return "other"


def act_kind(titles: Mapping[str, str]) -> str:
    """Kind of a generated act from its cleaned titles (see
    :data:`lr_fedlex.ACT_KINDS`), read from the German title, else the
    French, else the Italian one.

    * ``act``: federal acts and codes (``Bundesgesetz über ...``,
      ``Zollgesetz``, ``Loi fédérale ...``);
    * ``ordinance``: ordinances of the Federal Council or of the Federal
      Assembly (``Verordnung über ...``, ``Verordnung der Bundesversammlung
      ...``, ``Asylverordnung 1``);
    * ``departmental``: ordinances of a department, an office, a court or
      an authority (``Verordnung des EDI ...``, ``Ordonnance de la FINMA
      ...``);
    * ``other``: regulations, federal decrees, agreements, ...
    """
    for lang, kind_of in (
        ("de", _kind_de),
        ("fr", _kind_fr),
        ("it", _kind_it),
    ):
        title = (titles.get(lang) or "").strip()
        if title:
            return kind_of(title)
    return "other"


def _excluded(sr: str) -> bool:
    """Treaties (``0.``) and :data:`EXCLUDED_SR_PREFIXES`."""
    return sr.startswith("0") or sr.startswith(EXCLUDED_SR_PREFIXES)


def acts_from_rows(rows: Iterable[Mapping[str, str]]) -> list[FedlexAct]:
    """Generated acts from the rows of :func:`build_inventory_query`.

    One act per SR number (when two acts in force share one, the one with
    the latest applicable version, then the smallest URI), sorted by SR
    number. Rows without a plain SR number, an ELI URI under ``eli/cc/``,
    a language of :data:`lr_fedlex.LANGUAGES` or a title are skipped; for a
    language with several titles, the first in sorted order is kept so the
    output does not depend on row order.
    """
    titles: dict[str, dict[str, set[str]]] = collections.defaultdict(
        lambda: collections.defaultdict(set)
    )
    shorts: dict[str, dict[str, set[str]]] = collections.defaultdict(
        lambda: collections.defaultdict(set)
    )
    meta: dict[str, tuple[str, str]] = {}
    for row in rows:
        uri = row.get("act", "")
        sr = row.get("sr", "").strip()
        lang = _LANGUAGE_BY_CODE.get(row.get("lang", ""))
        title = _normalize_spaces(row.get("title", ""))
        if (
            not uri.startswith(f"{_ELI_PREFIX}eli/cc/")
            or not _SR_RE.fullmatch(sr)
            or _excluded(sr)
            or lang is None
            or not title
        ):
            continue
        meta[uri] = (sr, row.get("current", "")[:10])
        titles[uri][lang].add(title)
        short = _normalize_spaces(row.get("titleShort", ""))
        if short:
            shorts[uri][lang].add(short)
    chosen: dict[str, str] = {}
    for uri, (sr, current) in meta.items():
        other = chosen.get(sr)
        if other is None:
            chosen[sr] = uri
            continue
        # The latest applicable version wins, then the smallest URI.
        if current > meta[other][1] or (
            current == meta[other][1] and uri < other
        ):
            chosen[sr] = uri
    acts = []
    for sr in sorted(chosen):
        uri = chosen[sr]
        raw = {lang: sorted(titles[uri][lang])[0] for lang in titles[uri]}
        cleaned = {lang: clean_title(raw[lang]) for lang in raw}
        abbreviations = {}
        for lang in raw:
            for candidate in sorted(shorts[uri].get(lang, ())) or [""]:
                abbreviation = short_form(candidate, raw[lang])
                if abbreviation:
                    abbreviations[lang] = abbreviation
                    break
        record = {
            "sr": sr,
            "eli": uri[len(_ELI_PREFIX) :].strip("/"),
            "kind": act_kind(cleaned),
            "abbreviations": {
                lang: abbreviations[lang]
                for lang in LANGUAGES
                if lang in abbreviations
            },
            "titles": {
                lang: cleaned[lang] for lang in LANGUAGES if cleaned.get(lang)
            },
        }
        acts.append(act_from_record(record))
    return acts


def list_acts(
    client: SparqlClient,
    *,
    on: dt.date | None = None,
    prefixes: Iterable[str] = SR_PREFIXES,
    progress: Callable[[str, int], None] | None = None,
) -> list[FedlexAct]:
    """Acts in force on ``on`` (today by default), one query per SR prefix.

    Each query is read in pages of :data:`INVENTORY_PAGE` rows until a page
    comes back short. ``progress(prefix, rows)`` is called after each
    prefix. Raises :class:`lr_fedlex.FedlexError` when a query fails: a
    partial list would silently drop acts from the catalogue.
    """
    rows, _ = _list_rows(client, on or dt.date.today(), prefixes, progress)
    return acts_from_rows(rows)


def _list_rows(
    client: SparqlClient,
    on: dt.date,
    prefixes: Iterable[str],
    progress: Callable[[str, int], None] | None,
) -> tuple[list[dict[str, str]], dict[str, int]]:
    """Inventory rows, and the number of rows of each prefix."""
    rows: list[dict[str, str]] = []
    counts: dict[str, int] = {}
    for prefix in prefixes:
        found = 0
        for page in range(_MAX_PAGES):
            batch = client.sparql(
                build_inventory_query(
                    prefix,
                    on,
                    limit=INVENTORY_PAGE,
                    offset=page * INVENTORY_PAGE,
                )
            )
            rows.extend(batch)
            found += len(batch)
            if len(batch) < INVENTORY_PAGE:
                break
        else:
            raise ValueError(
                f"SR {prefix}*: still rows after {_MAX_PAGES} pages of "
                f"{INVENTORY_PAGE}; does the endpoint ignore OFFSET?"
            )
        counts[prefix] = found
        if progress is not None:
            progress(prefix, found)
    return rows, counts


def catalogue_json(acts: Iterable[FedlexAct], *, on: dt.date) -> str:
    """The content of a catalogue file (:func:`lr_fedlex.load_catalogue`).

    Deterministic, sorted by SR number, one act per line, so that a rebuild
    shows the acts that changed as line diffs.
    """
    records = sorted(
        (act_record(act) for act in acts), key=lambda record: record["sr"]
    )
    lines = [
        json.dumps(record, ensure_ascii=False, separators=(", ", ": "))
        for record in records
    ]
    body = ",\n    ".join(lines)
    acts_block = f"[\n    {body}\n  ]" if lines else "[]"
    header = json.dumps(SPARQL_URL, ensure_ascii=False)
    return (
        "{\n"
        f'  "source": {header},\n'
        f'  "in_force_on": "{on.isoformat()}",\n'
        f'  "acts": {acts_block}\n'
        "}\n"
    )


def catalogue_summary(catalogue: ActCatalogue, listed: int) -> list[str]:
    """Lines describing a built catalogue: acts per kind, abbreviations per
    language and the abbreviations several acts share (not resolved). The
    curated acts missing from the list are a :func:`catalogue_problems`
    problem."""
    kinds = collections.Counter(act.kind for act in catalogue.generated)
    lines = [
        f"{listed} acts in force listed; {len(catalogue.generated)} generated "
        f"entries beside {len(catalogue.curated)} curated acts.",
        "Kinds: "
        + ", ".join(
            f"{kind} {count}" for kind, count in sorted(kinds.items())
        ),
    ]
    for lang in LANGUAGES:
        with_abbreviation = sum(
            1
            for act in catalogue.generated
            if any(code == lang for code, _ in act.abbreviations)
        )
        lines.append(f"Abbreviation in {lang}: {with_abbreviation} acts.")
    lines.append(
        "Abbreviations resolved in citations: "
        f"{len(catalogue.generated_abbreviations)}."
    )
    owners: dict[str, set[str]] = collections.defaultdict(set)
    for act in catalogue.generated:
        for abbreviation in act.all_abbreviations:
            owners[normalize_act_key(abbreviation)].add(act.sr)
    shared = sorted(key for key, srs in owners.items() if len(srs) > 1)
    if shared:
        lines.append(
            f"Abbreviations of several acts, not resolved ({len(shared)}): "
            + ", ".join(
                f"{key} ({'/'.join(sorted(owners[key]))})" for key in shared
            )
        )
    return lines


@dataclass(frozen=True)
class CatalogueBuild:
    """A catalogue listed from Fedlex, ready to be written.

    ``warnings`` are the problems a forced build overrode
    (:func:`catalogue_problems`).
    """

    content: str
    acts: int
    summary: tuple[str, ...]
    warnings: tuple[str, ...] = ()

    @property
    def sha256(self) -> str:
        """SHA-256 of :attr:`content` (UTF-8)."""
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest()


class CatalogueRefusal(ValueError):
    """A listed catalogue looks partial; ``problems`` says why.

    ``build_catalogue(..., force=True)`` builds it anyway, with the problems
    as :attr:`CatalogueBuild.warnings`.
    """

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems))


def _by_first_digit(acts: Iterable[FedlexAct]) -> collections.Counter[str]:
    return collections.Counter(act.sr[:1] for act in acts)


def _dropped(old: int, new: int) -> bool:
    return new < old * (1 - MAX_DROP_SHARE)


def catalogue_problems(
    listed: Sequence[FedlexAct],
    counts: Mapping[str, int],
    previous: ActCatalogue | None = None,
) -> list[str]:
    """Why a listed catalogue looks partial (empty when it does not).

    Parameters
    ----------
    listed : Sequence[FedlexAct]
        The acts listed from Fedlex (:func:`acts_from_rows`).
    counts : Mapping[str, int]
        Rows each SR prefix returned.
    previous : ActCatalogue, optional
        The catalogue in use, to compare with.

    Returns
    -------
    list[str]
        One line per problem: a prefix returned no row although it holds
        acts (every first digit does, and so does a prefix under which
        ``previous`` has acts); a curated act other than a treaty is not
        listed; the generated acts dropped by more than
        :data:`MAX_DROP_SHARE` against ``previous``, in total or under a
        first digit of the SR number that held at least 20 acts.
    """
    problems: list[str] = []
    empty = [
        prefix
        for prefix, rows in counts.items()
        if rows == 0
        and (
            len(prefix) == 1
            or (
                previous is not None
                and any(
                    act.sr.startswith(prefix) for act in previous.generated
                )
            )
        )
    ]
    if empty:
        problems.append(
            "no row for SR "
            + ", ".join(f"{prefix}*" for prefix in empty)
            + " (a failed or truncated query?)"
        )
    listed_srs = {act.sr for act in listed}
    missing = [
        act.sr
        for act in CATALOGUE
        if not act.is_treaty and act.sr not in listed_srs
    ]
    if missing:
        problems.append(
            "curated acts not listed (repealed, or the query is wrong): SR "
            + ", ".join(missing)
        )
    if previous is not None:
        generated = ActCatalogue(CATALOGUE, listed).generated
        old, new = len(previous.generated), len(generated)
        if old and _dropped(old, new):
            problems.append(
                f"{new} acts instead of {old} in the catalogue in use "
                f"(more than {MAX_DROP_SHARE:.0%} fewer)"
            )
        before = _by_first_digit(previous.generated)
        after = _by_first_digit(generated)
        for digit in sorted(before):
            if before[digit] >= _MIN_COMPARED and _dropped(
                before[digit], after[digit]
            ):
                problems.append(
                    f"SR {digit}*: {after[digit]} acts instead of "
                    f"{before[digit]} (more than {MAX_DROP_SHARE:.0%} fewer)"
                )
    return problems


def build_catalogue(
    client: SparqlClient,
    *,
    on: dt.date,
    prefixes: Iterable[str] = SR_PREFIXES,
    min_acts: int = MIN_ACTS,
    progress: Callable[[str, int], None] | None = None,
    previous: ActCatalogue | None = None,
    force: bool = False,
) -> CatalogueBuild:
    """List the acts in force on ``on`` and render the catalogue file.

    Parameters
    ----------
    client : SparqlClient
        A :class:`lr_fedlex.FedlexClient`.
    on : datetime.date
        Reference date (``in_force_on`` of the file).
    prefixes : Iterable[str]
        SR prefixes, one query each (:data:`SR_PREFIXES`, or
        :data:`FINE_SR_PREFIXES` when Fedlex times out).
    min_acts : int
        Fewest acts accepted.
    progress : callable, optional
        ``progress(prefix, rows)`` after each prefix.
    previous : ActCatalogue, optional
        The catalogue in use (the file the build replaces), to compare with.
    force : bool
        Build even when :func:`catalogue_problems` finds problems; they come
        back as :attr:`CatalogueBuild.warnings`.

    Raises
    ------
    lr_fedlex.FedlexError
        When a query fails.
    CatalogueRefusal
        When the list looks partial and ``force`` is not set.
    ValueError
        When fewer than ``min_acts`` acts are listed, or the list is not
        consistent with the curated acts.
    """
    rows, counts = _list_rows(client, on, tuple(prefixes), progress)
    acts = acts_from_rows(rows)
    if len(acts) < min_acts:
        raise ValueError(
            f"only {len(acts)} acts listed (at least {min_acts} expected)"
        )
    # Raises on an inconsistent list (duplicate SR numbers).
    catalogue = ActCatalogue(CATALOGUE, acts)
    problems = catalogue_problems(acts, counts, previous)
    if problems and not force:
        raise CatalogueRefusal(problems)
    return CatalogueBuild(
        content=catalogue_json(acts, on=on),
        acts=len(acts),
        summary=tuple(catalogue_summary(catalogue, len(acts))),
        warnings=tuple(problems),
    )


def write_catalogue_file(path: str | os.PathLike[str], content: str) -> None:
    """Replace the file at ``path`` with ``content`` atomically.

    The content goes to a temporary file in the same directory (created when
    missing), which then replaces ``path`` (``os.replace``): a process
    reading the catalogue sees the old file or the new one, never a part.
    The file is readable by every user (web and Celery workers).
    """
    target = os.fspath(path)
    directory = os.path.dirname(target) or "."
    os.makedirs(directory, exist_ok=True)
    handle, temporary = tempfile.mkstemp(
        dir=directory, prefix=".catalogue-", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, 0o644)  # nosec B103 - public statute metadata
        os.replace(temporary, target)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise
