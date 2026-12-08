"""List the federal acts in force from Fedlex for the generated catalogue.

``scripts/build_fedlex_catalogue.py`` runs :func:`list_acts` and writes
:func:`catalogue_json` to ``lr_fedlex/catalogue_acts.json``, the generated
part of the catalogue (:mod:`lr_fedlex.catalogue`).

An act is listed when it is in force on the reference date, by the same rules
as the import (:func:`lr_fedlex.build_versions_query`): a
``jolux:ConsolidationAbstract`` classified in the internal Classified
Compilation (SR numbers ``1`` to ``9``; treaties, under ``0.``, are not
listed), without ``jolux:dateNoLongerInForce``, with a consolidated version
applicable on that date. The cantonal constitutions the Confederation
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
import json
import re

from typing import Callable, Iterable, Mapping, Protocol

from .catalogue import (
    LANGUAGES,
    FedlexAct,
    act_from_record,
    act_record,
)
from .client import SPARQL_URL

__all__ = [
    "EXCLUDED_SR_PREFIXES",
    "FINE_SR_PREFIXES",
    "SR_PREFIXES",
    "act_kind",
    "acts_from_rows",
    "build_inventory_query",
    "catalogue_json",
    "clean_title",
    "list_acts",
    "short_form",
]

#: First digits of the internal Classified Compilation, one query each.
SR_PREFIXES: tuple[str, ...] = tuple("123456789")
#: First two digits of the SR number (``10`` to ``99``), one query each: for
#: an endpoint that times out on the larger queries of :data:`SR_PREFIXES`.
FINE_SR_PREFIXES: tuple[str, ...] = tuple(
    f"{first}{second}" for first in SR_PREFIXES for second in "0123456789"
)
#: SR numbers left out: the cantonal constitutions (131.211 Zurich, ...).
EXCLUDED_SR_PREFIXES: tuple[str, ...] = ("131.2",)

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


def build_inventory_query(prefix: str, on: dt.date) -> str:
    """SPARQL listing the acts in force on ``on`` whose SR starts with
    ``prefix``, one row per (act, language, title, short title).

    ``current`` is the applicability date of the act's latest version
    applicable on ``on``; it picks one act when two acts in force share an
    SR number.
    """
    if not _PREFIX_RE.fullmatch(prefix) or prefix.startswith("0"):
        raise ValueError(f"invalid SR prefix: {prefix!r}")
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
      FILTER NOT EXISTS {{ ?act jolux:dateNoLongerInForce ?repealed }}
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
"""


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

    ``progress(prefix, rows)`` is called after each query. Raises
    :class:`lr_fedlex.FedlexError` when a query fails: a partial list
    would silently drop acts from the catalogue.
    """
    day = on or dt.date.today()
    rows: list[dict[str, str]] = []
    for prefix in prefixes:
        found = client.sparql(build_inventory_query(prefix, day))
        rows.extend(found)
        if progress is not None:
            progress(prefix, len(found))
    return acts_from_rows(rows)


def catalogue_json(acts: Iterable[FedlexAct], *, on: dt.date) -> str:
    """The content of :data:`lr_fedlex.GENERATED_ACTS_FILE`.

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
