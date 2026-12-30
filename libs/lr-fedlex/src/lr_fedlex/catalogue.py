"""Catalogue of the federal acts indexed from Fedlex.

Each :class:`FedlexAct` carries the act's number in the Classified Compilation
(SR / RS), its ELI path on Fedlex, and its official abbreviation and short title
in French, German and Italian.

The catalogue has two parts:

* :data:`CATALOGUE`, the hand-curated acts lawyers use most (the Constitution,
  the codes, the main procedural and social insurance acts, the ECHR, ...).
  SR numbers, ELI paths and abbreviations were checked against the Fedlex
  SPARQL endpoint (``jolux:titleShort`` of the act in force); titles are the
  official titles without the enactment date. ``aliases`` lists other
  abbreviations lawyers use for the same act: former names (``LEtr`` /
  ``AuG`` for the LEI), common forms without an official abbreviation
  (``Pacte ONU II``) and English forms (``ECHR``). These entries are
  authoritative.
* the generated acts: every act of the internal Classified Compilation in
  force, listed from Fedlex (:mod:`lr_fedlex.inventory`) into a catalogue
  file. An SR number of the curated catalogue keeps its curated entry.

:func:`default_catalogue` is both, curated acts first. Its generated acts
come from the file :func:`use_catalogue_file` names (the app passes the one
``manage.py build_fedlex_catalogue`` writes) when it exists and is valid,
else from the packaged ``catalogue_acts.json`` (a placeholder without acts).
The file is read once per process and again when it changes on disk
(checked every :data:`CATALOGUE_RECHECK_S` seconds); a process keeps the
catalogue it read when the file later disappears or becomes unusable.

:class:`ActCatalogue` resolves abbreviations: a curated abbreviation always
names its curated act; a generated one only when exactly one act uses it and
it is not withheld (:data:`WITHHELD_ABBREVIATIONS`, :data:`NOT_ACTS`, canton
codes). An ambiguous abbreviation resolves to nothing rather than to a guess.

Lookups ignore case, dots, spaces, hyphens and apostrophes, so ``cst``,
``Cst.`` and ``CST`` all find the Federal Constitution.
"""

from __future__ import annotations

import collections
import datetime as dt
import hashlib
import json
import logging
import os
import re
import threading
import time

from dataclasses import dataclass, replace
from importlib import resources
from typing import Any, Iterable, Mapping

__all__ = [
    "ACT_KINDS",
    "CANTONS",
    "CATALOGUE",
    "CATALOGUE_RECHECK_S",
    "FEDLEX_BASE_URL",
    "GENERATED_ACTS_FILE",
    "LANGUAGES",
    "NOT_ACTS",
    "WITHHELD_ABBREVIATIONS",
    "ActCatalogue",
    "CatalogueSource",
    "FedlexAct",
    "act_from_record",
    "act_record",
    "ambiguous_abbreviation",
    "catalogue_source",
    "default_catalogue",
    "find_act",
    "load_catalogue",
    "load_generated_acts",
    "normalize_act_key",
    "use_catalogue_file",
]

logger = logging.getLogger(__name__)

LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
FEDLEX_BASE_URL = "https://www.fedlex.admin.ch"
#: Package data file holding the generated part of the catalogue when no
#: catalogue file is used (:func:`use_catalogue_file`): a placeholder.
GENERATED_ACTS_FILE = "catalogue_acts.json"
#: Seconds between two checks of the catalogue file for a change.
CATALOGUE_RECHECK_S = 30.0
#: ``core``: the curated acts; then, for generated acts, from the official
#: title: federal acts (``act``), Federal Council and Federal Assembly
#: ordinances (``ordinance``), ordinances of a department, an office or an
#: authority (``departmental``), and the rest (regulations, decrees, ...).
#: ``treaty``: the curated treaties beside the ECHR and the UN Covenant II.
ACT_KINDS: tuple[str, ...] = (
    "core",
    "treaty",
    "act",
    "ordinance",
    "departmental",
    "other",
)

#: The kinds of the acts written in this module (:data:`CATALOGUE`).
CURATED_KINDS = frozenset({"core", "treaty"})

#: Canton codes: ``Art. 9 KV ZG`` names a cantonal act, so a code is never
#: read as the abbreviation of a federal act.
CANTONS: frozenset[str] = frozenset(
    "AG AI AR BE BL BS FR GE GL GR JU LU NE NW OW SG SH SO SZ TG TI UR VD VS "
    "ZG ZH".split()
)
#: Upper-case words that follow article numbers but are not acts: case-law
#: collections, official publications, the SR itself, roman numerals.
NOT_ACTS: frozenset[str] = frozenset(
    {
        "ATF",
        "BGE",
        "DTF",
        "JdT",
        "SJ",
        "RO",
        "AS",
        "FF",
        "BBl",
        "RS",
        "SR",
        "TF",
        "BGer",
        "CHF",
        "II",
        "III",
        "IV",
        "VI",
        "VII",
        "VIII",
        "IX",
        "XI",
        "XII",
    }
)
#: Abbreviations of generated acts that are never resolved, besides
#: :data:`NOT_ACTS` and :data:`CANTONS`: the abbreviations of cantonal acts
#: the corpus cites without their canton (``art. 61 LPA`` in a Geneva
#: decision is the Geneva administrative procedure act, not the federal
#: Animal Protection Act; ``StG`` is the tax act of many cantons and the
#: federal Stamp Duty Act; ``LT`` the Ticino tax act and the French name of
#: the Stamp Duty Act; ``PG`` a cantonal staff act and the Postal Act), the
#: Geneva acts the corpus cites most without their canton (``LCI``
#: constructions, ``LIPP`` income tax, ``LOJ`` courts, ``LIP`` public
#: education, ``LPol`` police), so a federal act given one of these names
#: never captures them, and the commentaries cited next to articles (``BSK``,
#: ``CR``, ...).
WITHHELD_ABBREVIATIONS: frozenset[str] = frozenset(
    {
        "LPA",
        "StG",
        "LT",
        "PG",
        "LCI",
        "LIPP",
        "LOJ",
        "LIP",
        "LPol",
        "BSK",
        "BK",
        "ZK",
        "CR",
        "CHK",
        "OFK",
        "SHK",
        "KUKO",
        "PC",
    }
)

_SR_RE = re.compile(r"(?:(?:RS|SR)\s*)?(\d+(?:\.\d+)*)", re.IGNORECASE)
_PLAIN_SR_RE = re.compile(r"\d+(?:\.\d+)*")
_KEY_STRIP_RE = re.compile(r"[\s.\-'\u2019]+")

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
# "dell'11 aprile 1889": the enactment date in an act's title
# (inventory.clean_title drops it; references ignores it in a text).
_TITLE_DATE_RE = re.compile(
    r"\s+(?:"
    rf"du\s+(?:1er|\d{{1,2}})\s+(?:{_MONTHS['fr']})"
    rf"|vom\s+\d{{1,2}}\.\s*(?:{_MONTHS['de']})"
    rf"|(?:del|dell['\u2019])\s*(?:1°|1o|\d{{1,2}})\s+(?:{_MONTHS['it']})"
    r")\s+\d{4}(?=[\s,;)]|$)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class FedlexAct:
    """One federal act of the catalogue.

    Parameters
    ----------
    sr
        Number in the Classified Compilation, e.g. ``"312.0"``.
    eli
        ELI path of the consolidated act, e.g. ``"eli/cc/2010/267"``.
    abbreviations
        ``(lang, abbreviation)`` pairs for ``fr``, ``de`` and ``it``.
    titles
        ``(lang, title)`` pairs for ``fr``, ``de`` and ``it``.
    aliases
        Other abbreviations that designate the same act.
    replaced_on
        Date (``YYYY-MM-DD``) on which this act replaced a repealed act
        classified under the same SR number (total revision), empty if none.
    previous_eli
        ELI path of that repealed act.
    kind
        One of :data:`ACT_KINDS`: ``core`` for the curated acts, otherwise
        the type of act read from its official title. Search ranks the
        articles of core acts first (see :func:`lr_fedlex.search_body`).

    ``annexes`` are the annexes whose articles are indexed too (``I``),
    designated ``5 annexe I``.

    A citation in a decision taken before ``replaced_on`` may refer to the
    repealed act's numbering (the 1992 LPD before 2023-09-01, the 1874
    Constitution before 2000) or, for an act that had no federal
    predecessor of the same name (CPP, CPC), to a cantonal code; see
    :meth:`predates`.

    Generated acts may lack an abbreviation (many ordinances have none) or
    a title in a language: the other languages fill in, and an act without
    any abbreviation is designated by its SR number (``RS 832.102``,
    ``SR 832.102`` in German).
    """

    sr: str
    eli: str
    abbreviations: tuple[tuple[str, str], ...]
    titles: tuple[tuple[str, str], ...]
    aliases: tuple[str, ...] = ()
    replaced_on: str = ""
    previous_eli: str = ""
    kind: str = "core"
    annexes: tuple[str, ...] = ()

    def abbreviation(self, lang: str) -> str:
        """Abbreviation in ``lang``, else in French, else in any language,
        else the SR number (``RS 832.102``)."""
        return _pick(self.abbreviations, lang) or (
            f"{'SR' if lang == 'de' else 'RS'} {self.sr}"
        )

    def title(self, lang: str) -> str:
        """Short title in ``lang`` (French, then any language, when there is
        none in ``lang``)."""
        return _pick(self.titles, lang)

    def label(self, lang: str) -> str:
        """``CPP (SR 312.0)``, or ``SR 832.102`` for an act without an
        abbreviation; used in command output."""
        abbreviation = _pick(self.abbreviations, lang)
        return (
            f"{abbreviation} (SR {self.sr})"
            if abbreviation
            else f"SR {self.sr}"
        )

    @property
    def all_abbreviations(self) -> tuple[str, ...]:
        """Every abbreviation of the act, official ones first, no duplicates."""
        seen: dict[str, None] = {}
        for _, abbreviation in self.abbreviations:
            seen.setdefault(abbreviation, None)
        for alias in self.aliases:
            seen.setdefault(alias, None)
        return tuple(seen)

    @property
    def is_curated(self) -> bool:
        """Whether the act is in this module's own catalogue: its
        abbreviations are known to name it in any text."""
        return self.kind in CURATED_KINDS

    @property
    def is_treaty(self) -> bool:
        """International treaties are classified under ``0.``."""
        return self.sr.startswith("0.")

    def url(
        self,
        lang: str,
        anchor: str | None = None,
        *,
        version: str | None = None,
    ) -> str:
        """Fedlex URL of the act in ``lang``.

        ``anchor`` is the element id Fedlex uses for an article (``art_429``,
        ``art_55_a``); ``version`` (``YYYY-MM-DD``) pins the consolidated
        version, which www.fedlex.admin.ch selects with ``?version=YYYYMMDD``:
        ``https://www.fedlex.admin.ch/eli/cc/2010/267/fr?version=20250401#art_429``.
        """
        language = lang if lang in LANGUAGES else LANGUAGES[0]
        url = f"{FEDLEX_BASE_URL}/{self.eli}/{language}"
        if version:
            url += f"?version={version.replace('-', '')}"
        return f"{url}#{anchor}" if anchor else url

    def predates(self, date: str) -> bool:
        """Whether ``date`` (``YYYY-MM-DD``) is before this act replaced its
        predecessor, i.e. a citation of that date may mean the old act."""
        return bool(self.replaced_on and date and date < self.replaced_on)


def _pick(pairs: tuple[tuple[str, str], ...], lang: str) -> str:
    values = {code: value for code, value in pairs if value}
    return (
        values.get(lang)
        or values.get(LANGUAGES[0])
        or next(iter(values.values()), "")
    )


def _act(
    sr: str,
    eli: str,
    *,
    fr: tuple[str, str],
    de: tuple[str, str],
    it: tuple[str, str],
    aliases: tuple[str, ...] = (),
    replaced: tuple[str, str] = ("", ""),
    kind: str = "core",
    annexes: tuple[str, ...] = (),
) -> FedlexAct:
    return FedlexAct(
        sr=sr,
        eli=eli,
        abbreviations=(("fr", fr[0]), ("de", de[0]), ("it", it[0])),
        titles=(("fr", fr[1]), ("de", de[1]), ("it", it[1])),
        aliases=aliases,
        replaced_on=replaced[0],
        previous_eli=replaced[1],
        kind=kind,
        annexes=annexes,
    )


CATALOGUE: tuple[FedlexAct, ...] = (
    _act(
        "101",
        "eli/cc/1999/404",
        fr=("Cst.", "Constitution fédérale de la Confédération suisse"),
        de=("BV", "Bundesverfassung der Schweizerischen Eidgenossenschaft"),
        it=("Cost.", "Costituzione federale della Confederazione Svizzera"),
        aliases=("Cst. féd.", "Cost. fed."),
        replaced=("2000-01-01", "eli/cc/1/1_1_1"),
    ),
    _act(
        "210",
        "eli/cc/24/233_245_233",
        fr=("CC", "Code civil suisse"),
        de=("ZGB", "Schweizerisches Zivilgesetzbuch"),
        it=("CC", "Codice civile svizzero"),
    ),
    _act(
        "220",
        "eli/cc/27/317_321_377",
        fr=("CO", "Code des obligations"),
        de=("OR", "Obligationenrecht"),
        it=("CO", "Codice delle obbligazioni"),
    ),
    _act(
        "311.0",
        "eli/cc/54/757_781_799",
        fr=("CP", "Code pénal suisse"),
        de=("StGB", "Schweizerisches Strafgesetzbuch"),
        it=("CP", "Codice penale svizzero"),
    ),
    _act(
        "311.1",
        "eli/cc/2006/551",
        fr=("DPMin", "Loi fédérale régissant la condition pénale des mineurs"),
        de=("JStG", "Bundesgesetz über das Jugendstrafrecht"),
        it=("DPMin", "Legge federale sul diritto penale minorile"),
    ),
    _act(
        "312.0",
        "eli/cc/2010/267",
        fr=("CPP", "Code de procédure pénale suisse"),
        de=("StPO", "Schweizerische Strafprozessordnung"),
        it=("CPP", "Codice di diritto processuale penale svizzero"),
        replaced=("2011-01-01", "eli/cc/50/685_709_769"),
    ),
    _act(
        "312.1",
        "eli/cc/2010/226",
        fr=(
            "PPMin",
            "Loi fédérale sur la procédure pénale applicable aux mineurs",
        ),
        de=("JStPO", "Schweizerische Jugendstrafprozessordnung"),
        it=("PPMin", "Legge federale di diritto processuale penale minorile"),
    ),
    _act(
        "312.5",
        "eli/cc/2008/232",
        fr=("LAVI", "Loi fédérale sur l'aide aux victimes d'infractions"),
        de=("OHG", "Bundesgesetz über die Hilfe an Opfer von Straftaten"),
        it=("LAV", "Legge federale concernente l'aiuto alle vittime di reati"),
        replaced=("2009-01-01", "eli/cc/1992/2465_2465_2465"),
    ),
    _act(
        "272",
        "eli/cc/2010/262",
        fr=("CPC", "Code de procédure civile"),
        de=("ZPO", "Schweizerische Zivilprozessordnung"),
        it=("CPC", "Codice di diritto processuale civile svizzero"),
        replaced=("2011-01-01", "eli/cc/2000/374"),
    ),
    _act(
        "281.1",
        "eli/cc/11/529_488_529",
        fr=("LP", "Loi fédérale sur la poursuite pour dettes et la faillite"),
        de=("SchKG", "Bundesgesetz über Schuldbetreibung und Konkurs"),
        it=("LEF", "Legge federale sulla esecuzione e sul fallimento"),
    ),
    _act(
        "291",
        "eli/cc/1988/1776_1776_1776",
        fr=("LDIP", "Loi fédérale sur le droit international privé"),
        de=("IPRG", "Bundesgesetz über das Internationale Privatrecht"),
        it=("LDIP", "Legge federale sul diritto internazionale privato"),
    ),
    _act(
        "173.110",
        "eli/cc/2006/218",
        fr=("LTF", "Loi sur le Tribunal fédéral"),
        de=("BGG", "Bundesgesetz über das Bundesgericht"),
        it=("LTF", "Legge sul Tribunale federale"),
        replaced=("2007-01-01", "eli/cc/60/271_269_275"),
    ),
    _act(
        "173.32",
        "eli/cc/2006/352",
        fr=("LTAF", "Loi sur le Tribunal administratif fédéral"),
        de=("VGG", "Bundesgesetz über das Bundesverwaltungsgericht"),
        it=("LTAF", "Legge sul Tribunale amministrativo federale"),
    ),
    _act(
        "173.71",
        "eli/cc/2010/444",
        fr=(
            "LOAP",
            "Loi fédérale sur l'organisation des autorités pénales de la "
            "Confédération",
        ),
        de=(
            "StBOG",
            "Bundesgesetz über die Organisation der Strafbehörden des Bundes",
        ),
        it=(
            "LOAP",
            "Legge federale sull'organizzazione delle autorità penali della "
            "Confederazione",
        ),
        replaced=("2011-01-01", "eli/cc/2003/314"),
    ),
    _act(
        "172.021",
        "eli/cc/1969/737_757_755",
        fr=("PA", "Loi fédérale sur la procédure administrative"),
        de=("VwVG", "Bundesgesetz über das Verwaltungsverfahren"),
        it=("PA", "Legge federale sulla procedura amministrativa"),
    ),
    _act(
        "142.20",
        "eli/cc/2007/758",
        fr=("LEI", "Loi fédérale sur les étrangers et l'intégration"),
        de=(
            "AIG",
            "Bundesgesetz über die Ausländerinnen und Ausländer und über die "
            "Integration",
        ),
        it=("LStrI", "Legge federale sugli stranieri e la loro integrazione"),
        # Names of the same act before the 2019 revision.
        aliases=("LEtr", "AuG", "LStr"),
        replaced=("2008-01-01", "eli/cc/49/279_279_293"),
    ),
    _act(
        "142.31",
        "eli/cc/1999/358",
        fr=("LAsi", "Loi sur l'asile"),
        de=("AsylG", "Asylgesetz"),
        it=("LAsi", "Legge sull'asilo"),
        replaced=("1999-10-01", "eli/cc/1980/1718_1718_1718"),
    ),
    _act(
        "741.01",
        "eli/cc/1959/679_705_685",
        fr=("LCR", "Loi fédérale sur la circulation routière"),
        de=("SVG", "Strassenverkehrsgesetz"),
        it=("LCStr", "Legge federale sulla circolazione stradale"),
    ),
    _act(
        "812.121",
        "eli/cc/1952/241_241_245",
        fr=(
            "LStup",
            "Loi fédérale sur les stupéfiants et les substances psychotropes",
        ),
        de=(
            "BetmG",
            "Bundesgesetz über die Betäubungsmittel und die psychotropen "
            "Stoffe",
        ),
        it=(
            "LStup",
            "Legge federale sugli stupefacenti e sulle sostanze psicotrope",
        ),
    ),
    _act(
        "235.1",
        "eli/cc/2022/491",
        fr=("LPD", "Loi fédérale sur la protection des données"),
        de=("DSG", "Bundesgesetz über den Datenschutz"),
        it=("LPD", "Legge federale sulla protezione dei dati"),
        aliases=("nLPD", "nDSG"),
        replaced=("2023-09-01", "eli/cc/1993/1945_1945_1945"),
    ),
    _act(
        "830.1",
        "eli/cc/2002/510",
        fr=(
            "LPGA",
            "Loi fédérale sur la partie générale du droit des assurances "
            "sociales",
        ),
        de=(
            "ATSG",
            "Bundesgesetz über den Allgemeinen Teil des "
            "Sozialversicherungsrechts",
        ),
        it=(
            "LPGA",
            "Legge federale sulla parte generale del diritto delle "
            "assicurazioni sociali",
        ),
    ),
    _act(
        "832.20",
        "eli/cc/1982/1676_1676_1676",
        fr=("LAA", "Loi fédérale sur l'assurance-accidents"),
        de=("UVG", "Bundesgesetz über die Unfallversicherung"),
        it=(
            "LAINF",
            "Legge federale sull'assicurazione contro gli infortuni",
        ),
    ),
    _act(
        "831.20",
        "eli/cc/1959/827_857_845",
        fr=("LAI", "Loi fédérale sur l'assurance-invalidité"),
        de=("IVG", "Bundesgesetz über die Invalidenversicherung"),
        it=("LAI", "Legge federale sull'assicurazione per l'invalidità"),
    ),
    _act(
        "831.10",
        "eli/cc/63/837_843_843",
        fr=("LAVS", "Loi fédérale sur l'assurance-vieillesse et survivants"),
        de=(
            "AHVG",
            "Bundesgesetz über die Alters- und Hinterlassenenversicherung",
        ),
        it=(
            "LAVS",
            "Legge federale sull'assicurazione per la vecchiaia e per i "
            "superstiti",
        ),
    ),
    _act(
        "837.0",
        "eli/cc/1982/2184_2184_2184",
        fr=(
            "LACI",
            "Loi fédérale sur l'assurance-chômage obligatoire et l'indemnité "
            "en cas d'insolvabilité",
        ),
        de=(
            "AVIG",
            "Bundesgesetz über die obligatorische Arbeitslosenversicherung "
            "und die Insolvenzentschädigung",
        ),
        it=(
            "LADI",
            "Legge federale sull'assicurazione obbligatoria contro la "
            "disoccupazione e l'indennità per insolvenza",
        ),
    ),
    _act(
        "822.11",
        "eli/cc/1966/57_57_57",
        fr=(
            "LTr",
            "Loi fédérale sur le travail dans l'industrie, l'artisanat et le "
            "commerce",
        ),
        de=(
            "ArG",
            "Bundesgesetz über die Arbeit in Industrie, Gewerbe und Handel",
        ),
        it=(
            "LL",
            "Legge federale sul lavoro nell'industria, nell'artigianato e nel "
            "commercio",
        ),
    ),
    _act(
        "955.0",
        "eli/cc/1998/892_892_892",
        fr=(
            "LBA",
            "Loi fédérale concernant la lutte contre le blanchiment d'argent "
            "et le financement du terrorisme",
        ),
        de=(
            "GwG",
            "Bundesgesetz über die Bekämpfung der Geldwäscherei und der "
            "Terrorismusfinanzierung",
        ),
        it=(
            "LRD",
            "Legge federale relativa alla lotta contro il riciclaggio di "
            "denaro e il finanziamento del terrorismo",
        ),
    ),
    _act(
        "170.32",
        "eli/cc/1958/1413_1483_1489",
        fr=(
            "LRCF",
            "Loi fédérale sur la responsabilité de la Confédération, des "
            "membres de ses autorités et de ses fonctionnaires",
        ),
        de=(
            "VG",
            "Bundesgesetz über die Verantwortlichkeit des Bundes sowie seiner "
            "Behördemitglieder und Beamten",
        ),
        it=(
            "LResp",
            "Legge federale su la responsabilità della Confederazione, dei "
            "membri delle autorità federali e dei funzionari federali",
        ),
    ),
    _act(
        "0.101",
        "eli/cc/1974/2151_2151_2151",
        fr=(
            "CEDH",
            "Convention de sauvegarde des droits de l'homme et des libertés "
            "fondamentales",
        ),
        de=(
            "EMRK",
            "Konvention zum Schutze der Menschenrechte und Grundfreiheiten",
        ),
        it=(
            "CEDU",
            "Convenzione per la salvaguardia dei diritti dell'uomo e delle "
            "libertà fondamentali",
        ),
        aliases=("ECHR",),
    ),
    _act(
        "0.103.2",
        "eli/cc/1993/750_750_750",
        # Fedlex has no official abbreviation for this covenant; these are
        # the forms the Federal Supreme Court uses.
        fr=(
            "Pacte ONU II",
            "Pacte international relatif aux droits civils et politiques",
        ),
        de=(
            "UNO-Pakt II",
            "Internationaler Pakt über bürgerliche und politische Rechte",
        ),
        it=(
            "Patto ONU II",
            "Patto internazionale relativo ai diritti civili e politici",
        ),
        aliases=("Pacte II ONU", "Patto II ONU", "PIDCP", "ICCPR"),
    ),
    # Treaties the decisions cite most, beside the two above; of their annexes
    # only those named are indexed. Abbreviations: the forms the Federal Supreme Court and
    # the Federal Administrative Court use, Fedlex having few official ones.
    _act(
        "0.107",
        "eli/cc/1998/2055_2055_2055",
        fr=("CDE", "Convention relative aux droits de l'enfant"),
        de=("KRK", "Übereinkommen über die Rechte des Kindes"),
        it=("CDF", "Convenzione sui diritti del fanciullo"),
        aliases=(
            "UNO-KRK",
            "CRC",
        ),
        kind="treaty",
    ),
    _act(
        "0.142.112.681",
        "eli/cc/2002/243",
        fr=(
            "ALCP",
            "Accord entre la Confédération suisse, d'une part, et la Communauté européenne et ses États membres, d'autre part, sur la libre circulation des personnes",
        ),
        de=(
            "FZA",
            "Abkommen zwischen der Schweizerischen Eidgenossenschaft einerseits und der Europäischen Gemeinschaft und ihren Mitgliedstaaten andererseits über die Freizügigkeit",
        ),
        it=(
            "ALC",
            "Accordo tra la Confederazione Svizzera, da una parte, e la Comunità europea ed i suoi Stati membri, dall'altra, sulla libera circolazione delle persone",
        ),
        kind="treaty",
        annexes=("I",),
    ),
    _act(
        "0.275.12",
        "eli/cc/2010/801",
        fr=(
            "CL",
            "Convention concernant la compétence judiciaire, la reconnaissance et l'exécution des décisions en matière civile et commerciale (Convention de Lugano)",
        ),
        de=(
            "LugÜ",
            "Übereinkommen über die gerichtliche Zuständigkeit und die Anerkennung und Vollstreckung von Entscheidungen in Zivil- und Handelssachen (Lugano-Übereinkommen)",
        ),
        it=(
            "CLug",
            "Convenzione concernente la competenza giurisdizionale, il riconoscimento e l'esecuzione delle decisioni in materia civile e commerciale (Convenzione di Lugano)",
        ),
        aliases=(
            "CLug 2007",
            "LugÜ 2007",
        ),
        replaced=("2011-01-01", "eli/cc/1991/2436_2436_2436"),
        kind="treaty",
    ),
    _act(
        "0.221.211.1",
        "eli/cc/1991/307_307_307",
        fr=(
            "CVIM",
            "Convention des Nations Unies sur les contrats de vente internationale de marchandises",
        ),
        de=(
            "CISG",
            "Übereinkommen der Vereinten Nationen über Verträge über den internationalen Warenkauf",
        ),
        it=(
            "CISG",
            "Convenzione delle Nazioni Unite sui contratti di compravendita internazionale di merci",
        ),
        aliases=("UN-Kaufrecht",),
        kind="treaty",
    ),
    _act(
        "0.142.30",
        "eli/cc/1955/443_461_469",
        fr=("Conv. réfugiés", "Convention relative au statut des réfugiés"),
        de=("FK", "Abkommen über die Rechtsstellung der Flüchtlinge"),
        it=("Conv. rifugiati", "Convenzione sullo statuto dei rifugiati"),
        aliases=("Flüchtlingskonvention",),
        kind="treaty",
    ),
    _act(
        "0.211.230.02",
        "eli/cc/1983/1694_1694_1694",
        fr=(
            "CLaH80",
            "Convention sur les aspects civils de l'enlèvement international d'enfants",
        ),
        de=(
            "HKÜ",
            "Übereinkommen über die zivilrechtlichen Aspekte internationaler Kindesentführung",
        ),
        it=(
            "CLaH80",
            "Convenzione sugli aspetti civili del rapimento internazionale dei minori",
        ),
        aliases=(
            "CEIE",
            "CLaH 80",
        ),
        kind="treaty",
    ),
    _act(
        "0.211.231.011",
        "eli/cc/2009/380",
        fr=(
            "CLaH96",
            "Convention concernant la compétence, la loi applicable, la reconnaissance, l'exécution et la coopération en matière de responsabilité parentale et de mesures de protection des enfants",
        ),
        de=(
            "HKsÜ",
            "Übereinkommen über die Zuständigkeit, das anzuwendende Recht, die Anerkennung, Vollstreckung und Zusammenarbeit auf dem Gebiet der elterlichen Verantwortung und der Massnahmen zum Schutz von Kindern",
        ),
        it=(
            "CLaH96",
            "Convenzione concernente la competenza, la legge applicabile, il riconoscimento, l'esecuzione e la cooperazione in materia di responsabilità genitoriale e di misure di protezione dei minori",
        ),
        aliases=(
            "CLaH 96",
            "KSÜ",
        ),
        kind="treaty",
    ),
    _act(
        "0.103.1",
        "eli/cc/1993/725_725_725",
        fr=(
            "Pacte ONU I",
            "Pacte international relatif aux droits économiques, sociaux et culturels",
        ),
        de=(
            "UNO-Pakt I",
            "Internationaler Pakt über wirtschaftliche, soziale und kulturelle Rechte",
        ),
        it=(
            "Patto ONU I",
            "Patto internazionale relativo ai diritti economici, sociali e culturali",
        ),
        aliases=(
            "Pacte I ONU",
            "Patto I ONU",
            "PIDESC",
            "ICESCR",
        ),
        kind="treaty",
    ),
    _act(
        "0.105",
        "eli/cc/1987/1307_1307_1307",
        fr=(
            "Conv. torture",
            "Convention contre la torture et autres peines ou traitements cruels, inhumains ou dégradants",
        ),
        de=(
            "FoK",
            "Übereinkommen gegen Folter und andere grausame, unmenschliche oder erniedrigende Behandlung oder Strafe",
        ),
        it=(
            "Conv. tortura",
            "Convenzione contro la tortura ed altre pene o trattamenti crudeli, inumani o degradanti",
        ),
        aliases=("CAT",),
        kind="treaty",
    ),
    _act(
        "0.108",
        "eli/cc/1999/239",
        fr=(
            "CEDEF",
            "Convention sur l'élimination de toutes les formes de discrimination à l'égard des femmes",
        ),
        de=(
            "CEDAW",
            "Übereinkommen zur Beseitigung jeder Form von Diskriminierung der Frau",
        ),
        it=(
            "CEDAW",
            "Convenzione sull'eliminazione di ogni forma di discriminazione nei confronti della donna",
        ),
        kind="treaty",
    ),
    _act(
        "0.109",
        "eli/cc/2014/245",
        fr=(
            "CDPH",
            "Convention relative aux droits des personnes handicapées",
        ),
        de=(
            "BRK",
            "Übereinkommen über die Rechte von Menschen mit Behinderungen",
        ),
        it=("CDPD", "Convenzione sui diritti delle persone con disabilità"),
        aliases=(
            "UNO-BRK",
            "CRPD",
        ),
        kind="treaty",
    ),
    _act(
        "0.311.35",
        "eli/cc/2018/168",
        fr=(
            "Convention d'Istanbul",
            "Convention du Conseil de l'Europe sur la prévention et la lutte contre la violence à l'égard des femmes et la violence domestique",
        ),
        de=(
            "Istanbul-Konvention",
            "Übereinkommen des Europarats zur Verhütung und Bekämpfung von Gewalt gegen Frauen und häuslicher Gewalt",
        ),
        it=(
            "Convenzione di Istanbul",
            "Convenzione del Consiglio d'Europa sulla prevenzione e la lotta contro la violenza nei confronti delle donne e la violenza domestica",
        ),
        kind="treaty",
    ),
    _act(
        "0.351.1",
        "eli/cc/1967/831_871_866",
        fr=(
            "CEEJ",
            "Convention européenne d'entraide judiciaire en matière pénale",
        ),
        de=(
            "EUeR",
            "Europäisches Übereinkommen über die Rechtshilfe in Strafsachen",
        ),
        it=(
            "CEAG",
            "Convenzione europea di assistenza giudiziaria in materia penale",
        ),
        kind="treaty",
    ),
    _act(
        "0.353.1",
        "eli/cc/1967/814_854_850",
        fr=("CEExtr", "Convention européenne d'extradition"),
        de=("EAUe", "Europäisches Auslieferungsübereinkommen"),
        it=("CEEstr", "Convenzione europea di estradizione"),
        kind="treaty",
    ),
    _act(
        "0.274.131",
        "eli/cc/1994/2809_2809_2809",
        fr=(
            "CLaH65",
            "Convention relative à la signification et à la notification à l'étranger des actes judiciaires et extrajudiciaires en matière civile ou commerciale",
        ),
        de=(
            "HZÜ",
            "Übereinkommen über die Zustellung gerichtlicher und aussergerichtlicher Schriftstücke im Ausland in Zivil- und Handelssachen",
        ),
        it=(
            "CLaH65",
            "Convenzione relativa alla notificazione e alla comunicazione all'estero degli atti giudiziari e extragiudiziari in materia civile o commerciale",
        ),
        aliases=(
            "HZÜ65",
            "CLaH 65",
        ),
        kind="treaty",
    ),
    _act(
        "0.274.132",
        "eli/cc/1994/2824_2824_2824",
        fr=(
            "CLaH70",
            "Convention sur l'obtention des preuves à l'étranger en matière civile ou commerciale",
        ),
        de=(
            "HBÜ",
            "Übereinkommen über die Beweisaufnahme im Ausland in Zivil- und Handelssachen",
        ),
        it=(
            "CLaH70",
            "Convenzione sull'assunzione all'estero delle prove in materia civile o commerciale",
        ),
        aliases=(
            "HBewÜ",
            "CLaH 70",
        ),
        kind="treaty",
    ),
    _act(
        "0.211.221.311",
        "eli/cc/2003/99",
        fr=(
            "CLaH93",
            "Convention sur la protection des enfants et la coopération en matière d'adoption internationale",
        ),
        de=(
            "HAÜ",
            "Übereinkommen über den Schutz von Kindern und die Zusammenarbeit auf dem Gebiet der internationalen Adoption",
        ),
        it=(
            "CLaH93",
            "Convenzione sulla protezione dei minori e sulla cooperazione in materia di adozione internazionale",
        ),
        aliases=("CLaH 93",),
        kind="treaty",
    ),
    _act(
        "0.232.142.2",
        "eli/cc/2007/849",
        fr=("CBE", "Convention sur le brevet européen"),
        de=("EPÜ", "Europäisches Patentübereinkommen"),
        it=("CBE", "Convenzione sul brevetto europeo"),
        aliases=(
            "CBE 2000",
            "EPÜ 2000",
        ),
        kind="treaty",
    ),
    _act(
        "0.831.109.268.1",
        "eli/cc/2012/323",
        fr=(
            "règlement (CE) n° 883/2004",
            "Règlement (CE) n° 883/2004 portant sur la coordination des systèmes de sécurité sociale",
        ),
        de=(
            "Verordnung (EG) Nr. 883/2004",
            "Verordnung (EG) Nr. 883/2004 zur Koordinierung der Systeme der sozialen Sicherheit",
        ),
        it=(
            "regolamento (CE) n. 883/2004",
            "Regolamento (CE) n. 883/2004 relativo al coordinamento dei sistemi di sicurezza sociale",
        ),
        aliases=(
            "règlement n° 883/2004",
            "règlement (CE) no 883/2004",
            "Verordnung Nr. 883/2004",
            "VO Nr. 883/2004",
            "VO (EG) Nr. 883/2004",
            "regolamento n. 883/2004",
        ),
        kind="treaty",
    ),
)


def normalize_act_key(name: str) -> str:
    """Lookup key for an abbreviation: case-, dot- and space-insensitive."""
    return _KEY_STRIP_RE.sub("", name.casefold())


def _written_key(name: str) -> str:
    """Lookup key of a generated abbreviation: dot-, space- and
    hyphen-insensitive, case kept (``LPAc``, the Water Protection Act, is not
    ``LPAC``)."""
    return _KEY_STRIP_RE.sub("", name)


_EXACT_GAP_RE = re.compile(r"[\s\-]+")


def _exact_key(name: str) -> str:
    """Key of a generated abbreviation as written: case kept, dots dropped,
    a hyphen or a space kept as one separator (``OASA``, the ordinance on
    foreigners' admission, is not ``OAS-A``, a departmental ordinance)."""
    return _EXACT_GAP_RE.sub("-", name.replace(".", "")).strip("-")


def act_record(act: FedlexAct) -> dict[str, Any]:
    """JSON record of a generated act (see :func:`act_from_record`)."""
    return {
        "sr": act.sr,
        "eli": act.eli,
        "kind": act.kind,
        "abbreviations": dict(act.abbreviations),
        "titles": dict(act.titles),
    }


def _language_pairs(value: Any) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, Mapping):
        return ()
    pairs = []
    for lang in LANGUAGES:
        text = value.get(lang)
        if isinstance(text, str) and text.strip():
            pairs.append((lang, text.strip()))
    return tuple(pairs)


def act_from_record(record: Mapping[str, Any]) -> FedlexAct:
    """A generated act from its JSON record (:func:`act_record`).

    Raises
    ------
    ValueError
        When the record has no plain SR number, no ELI path under
        ``eli/cc/``, no title or a kind outside :data:`ACT_KINDS` (``core``
        is reserved for the curated acts).
    """
    sr = str(record.get("sr") or "").strip()
    eli = str(record.get("eli") or "").strip()
    kind = str(record.get("kind") or "").strip()
    titles = _language_pairs(record.get("titles"))
    if not _PLAIN_SR_RE.fullmatch(sr):
        raise ValueError(f"invalid SR number in catalogue record: {sr!r}")
    if not eli.startswith("eli/cc/"):
        raise ValueError(f"invalid ELI path for SR {sr}: {eli!r}")
    if not titles:
        raise ValueError(f"no title for SR {sr}")
    if kind not in ACT_KINDS or kind in CURATED_KINDS:
        raise ValueError(f"invalid kind for SR {sr}: {kind!r}")
    return FedlexAct(
        sr=sr,
        eli=eli,
        abbreviations=_language_pairs(record.get("abbreviations")),
        titles=titles,
        kind=kind,
    )


def _read_catalogue(text: str) -> tuple[tuple[FedlexAct, ...], str]:
    """Generated acts and reference date (``in_force_on``) of a file."""
    payload = json.loads(text)
    records = payload.get("acts") if isinstance(payload, Mapping) else None
    if not isinstance(records, list):
        raise ValueError("the catalogue file has no list of acts")
    acts = []
    for record in records:
        if not isinstance(record, Mapping):
            raise ValueError(f"invalid catalogue record: {record!r}")
        acts.append(act_from_record(record))
    return tuple(acts), str(payload.get("in_force_on") or "")


def _packaged_text() -> str:
    return (
        resources.files("lr_fedlex")
        .joinpath(GENERATED_ACTS_FILE)
        .read_text(encoding="utf-8")
    )


def load_generated_acts(text: str | None = None) -> tuple[FedlexAct, ...]:
    """The generated acts of a catalogue file's ``text`` (default: the
    packaged :data:`GENERATED_ACTS_FILE`).

    The file is written by :func:`lr_fedlex.inventory.catalogue_json`: an
    object whose ``acts`` lists one :func:`act_record` per act, sorted by
    SR number.

    Raises
    ------
    ValueError
        When the file is not such an object or a record is invalid.
    """
    return _read_catalogue(_packaged_text() if text is None else text)[0]


_WITHHELD_KEYS = frozenset(
    normalize_act_key(word)
    for word in (*WITHHELD_ABBREVIATIONS, *NOT_ACTS, *CANTONS)
)


def _withheld(key: str) -> bool:
    """Whether a generated abbreviation never resolves on its own."""
    return len(key) < 2 or key.isdigit() or key in _WITHHELD_KEYS


class ActCatalogue:
    """Curated and generated acts, looked up by abbreviation or SR number.

    Parameters
    ----------
    curated
        The hand-curated acts (:data:`CATALOGUE`). Their SR numbers and
        abbreviations must be unique; they win over generated entries.
    generated
        Acts listed from Fedlex. An entry whose SR number is curated is left
        out, and a generated act loses the abbreviations a curated act uses
        (a citation of "art. 5 CO" means the Code of Obligations). A
        generated abbreviation resolves only as written (case kept: the
        Water Protection Act's ``LPAc`` does not resolve a cantonal
        ``LPAC``) and when it is not withheld (:data:`WITHHELD_ABBREVIATIONS`,
        :data:`NOT_ACTS`, canton codes, a single character or digits only):
        first in its exact form, when no other generated act writes it the
        same way (``OASA`` and ``OAS-A``, ``KLV`` and ``KlV`` are four
        acts), then without its hyphens, when no other generated act writes
        it so (``OASA`` finds an act written only ``OAS-A``).

    Raises
    ------
    ValueError
        On a duplicate SR number or an abbreviation shared by two curated
        acts.
    """

    def __init__(
        self,
        curated: Iterable[FedlexAct],
        generated: Iterable[FedlexAct] = (),
    ) -> None:
        by_sr: dict[str, FedlexAct] = {}
        by_key: dict[str, FedlexAct] = {}
        for act in curated:
            if act.sr in by_sr:
                raise ValueError(f"duplicate SR number in catalogue: {act.sr}")
            by_sr[act.sr] = act
            for abbreviation in act.all_abbreviations:
                key = normalize_act_key(abbreviation)
                other = by_key.get(key)
                if other is not None and other.sr != act.sr:
                    raise ValueError(
                        f"abbreviation {abbreviation!r} is ambiguous "
                        f"({other.sr} and {act.sr})"
                    )
                by_key[key] = act
        self.curated: tuple[FedlexAct, ...] = tuple(by_sr.values())
        curated_srs = set(by_sr)
        curated_keys = frozenset(by_key)
        kept: list[FedlexAct] = []
        for act in generated:
            if act.sr in curated_srs:
                continue
            if act.sr in by_sr:
                raise ValueError(f"duplicate SR number in catalogue: {act.sr}")
            act = replace(
                act,
                abbreviations=tuple(
                    (lang, abbreviation)
                    for lang, abbreviation in act.abbreviations
                    if normalize_act_key(abbreviation) not in curated_keys
                ),
            )
            by_sr[act.sr] = act
            kept.append(act)
        self.generated: tuple[FedlexAct, ...] = tuple(kept)
        self.acts: tuple[FedlexAct, ...] = (*self.curated, *self.generated)
        claims: dict[str, set[str]] = collections.defaultdict(set)
        exact_claims: dict[str, set[str]] = collections.defaultdict(set)
        written_claims: dict[str, set[str]] = collections.defaultdict(set)
        for act in kept:
            for abbreviation in act.all_abbreviations:
                claims[normalize_act_key(abbreviation)].add(act.sr)
                exact_claims[_exact_key(abbreviation)].add(act.sr)
                written_claims[_written_key(abbreviation)].add(act.sr)
        resolvable: dict[str, None] = {}
        by_exact: dict[str, FedlexAct] = {}
        by_written: dict[str, FedlexAct] = {}
        for act in kept:
            for abbreviation in act.all_abbreviations:
                if _withheld(normalize_act_key(abbreviation)):
                    continue
                exact = _exact_key(abbreviation)
                written = _written_key(abbreviation)
                if len(exact_claims[exact]) == 1:
                    by_exact[exact] = act
                    resolvable.setdefault(abbreviation, None)
                if len(written_claims[written]) == 1:
                    by_written[written] = act
                    resolvable.setdefault(abbreviation, None)
        self._by_sr = by_sr
        self._by_key = by_key
        self._by_exact = by_exact
        self._by_written = by_written
        self._ambiguous = frozenset(
            key
            for key, srs in claims.items()
            if len(srs) > 1 or _withheld(key)
        ) | (_WITHHELD_KEYS - curated_keys)
        #: Abbreviations of the curated acts; citations match them in any
        #: case (``cst``, ``Cst.``).
        self.curated_abbreviations: tuple[str, ...] = tuple(
            dict.fromkeys(
                abbreviation
                for act in self.curated
                for abbreviation in act.all_abbreviations
            )
        )
        #: Generated abbreviations that resolve. Citations match them only as
        #: written: ``LA`` is the Aviation Act, ``la`` an article.
        self.generated_abbreviations: tuple[str, ...] = tuple(resolvable)

    def find(self, name_or_sr: str | None) -> FedlexAct | None:
        """The act of an abbreviation (any language) or an SR number.

        ``"CPP"``, ``"StPO"``, ``"cpp"``, ``"312.0"`` and ``"RS 312.0"`` all
        return the Criminal Procedure Code; a generated abbreviation is
        found only as written (``"LAMal"``, not ``"LAMAL"``). Returns
        ``None`` for anything that is not in the catalogue and for
        ambiguous abbreviations.
        """
        if not name_or_sr:
            return None
        text = str(name_or_sr).strip()
        if not text:
            return None
        sr_match = _SR_RE.fullmatch(text)
        if sr_match:
            return self._by_sr.get(sr_match.group(1))
        curated = self._by_key.get(normalize_act_key(text))
        if curated is not None:
            return curated
        return self._by_exact.get(_exact_key(text)) or self._by_written.get(
            _written_key(text)
        )

    def ambiguous(self, name: str | None) -> bool:
        """Whether ``name`` is an abbreviation the catalogue refuses to
        resolve: withheld, or used by several generated acts (in any case,
        with or without hyphens) without naming one of them as written."""
        if not name or not str(name).strip():
            return False
        text = str(name).strip()
        key = normalize_act_key(text)
        if key in self._by_key or self.find(text) is not None:
            return False
        return key in self._ambiguous


@dataclass(frozen=True)
class CatalogueSource:
    """The catalogue in use and the file its generated acts come from.

    ``path`` is the catalogue file in use (:func:`use_catalogue_file`), or
    ``""`` when none is. The packaged :data:`GENERATED_ACTS_FILE` is read
    instead when there is no file at ``path``, or when it is unusable:
    ``error`` then says why. ``sha256`` and ``in_force_on`` describe the
    file read, ``modified`` is the modification time of the file at
    ``path`` (UTC, ISO 8601) and ``signature`` what tells a change of it.
    """

    catalogue: ActCatalogue
    path: str = ""
    sha256: str = ""
    in_force_on: str = ""
    modified: str = ""
    error: str = ""
    signature: tuple[int, int, int] | None = None

    @property
    def packaged(self) -> bool:
        """Whether the generated acts are the packaged ones."""
        return self.signature is None or bool(self.error)


def _signature(path: str) -> tuple[int, int, int] | None:
    """Identity of the file at ``path`` (``None`` when there is none)."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)


def _from_text(text: str, **fields: Any) -> CatalogueSource:
    acts, in_force_on = _read_catalogue(text)
    return CatalogueSource(
        catalogue=ActCatalogue(CATALOGUE, acts),
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        in_force_on=in_force_on,
        **fields,
    )


def _packaged(**fields: Any) -> CatalogueSource:
    try:
        return _from_text(_packaged_text(), **fields)
    except Exception as exc:  # the lib suite checks the packaged file
        logger.warning("Packaged Fedlex catalogue unusable: %s", exc)
        return CatalogueSource(catalogue=ActCatalogue(CATALOGUE), **fields)


def load_catalogue(
    path: str | os.PathLike[str] | None = None,
) -> CatalogueSource:
    """The catalogue with the generated acts of the file at ``path``.

    Parameters
    ----------
    path : str or os.PathLike, optional
        A catalogue file (:func:`lr_fedlex.inventory.catalogue_json`). When
        it is not given or does not exist, the packaged
        :data:`GENERATED_ACTS_FILE` is read.

    Returns
    -------
    CatalogueSource
        The catalogue and where its generated acts come from. A file that
        cannot be read or is not a valid catalogue logs a warning and gives
        the packaged acts, with ``error`` set; it never raises.
    """
    source = _load(os.fspath(path) if path else "")
    if source.error:
        _warn_unusable(source)
    return source


def _load(location: str) -> CatalogueSource:
    """:func:`load_catalogue` without the warning."""
    signature = _signature(location) if location else None
    if signature is None:
        return _packaged(path=location)
    try:
        with open(location, encoding="utf-8") as handle:
            text = handle.read()
        modified = dt.datetime.fromtimestamp(
            signature[0] / 1e9, tz=dt.timezone.utc
        ).isoformat(timespec="seconds")
        return _from_text(
            text, path=location, modified=modified, signature=signature
        )
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        return _packaged(path=location, error=error, signature=signature)


def _warn_unusable(source: CatalogueSource) -> None:
    logger.warning(
        "Fedlex catalogue %s unusable (%s); using the packaged one.",
        source.path,
        source.error,
    )


_lock = threading.Lock()
_path = ""
_current: CatalogueSource | None = None
# Signature of the file at _path when it was last examined.
_seen: tuple[int, int, int] | None = None
_checked = 0.0


def use_catalogue_file(path: str | os.PathLike[str] | None) -> None:
    """Read the generated acts from the file at ``path`` from now on.

    The file is read on the next use of the catalogue, then again whenever
    it changes on disk (checked at most every :data:`CATALOGUE_RECHECK_S`
    seconds), so a rebuilt catalogue reaches running processes without a
    restart. A file that disappears or becomes unusable after it was read
    keeps the catalogue read from it, with one warning. ``None`` or ``""``
    uses the packaged acts.
    """
    global _path, _current, _seen
    with _lock:
        _path = os.fspath(path) if path else ""
        _current = None
        _seen = None


def _reload(current: CatalogueSource | None) -> CatalogueSource:
    """The catalogue to use after examining the file (under ``_lock``)."""
    global _seen
    signature = _signature(_path) if _path else None
    if current is not None and signature == _seen:
        return current
    _seen = signature
    loaded = _load(_path)
    if current is None or current.packaged or not loaded.packaged:
        if loaded.error:
            _warn_unusable(loaded)
        return loaded
    # A process that read a good file keeps its acts when the file is
    # deleted, cannot be read or is replaced by an invalid one.
    logger.warning(
        "Fedlex catalogue %s is %s; keeping the catalogue read from it "
        "earlier (%d acts, SHA-256 %s).",
        _path,
        f"unusable ({loaded.error})" if loaded.error else "missing",
        len(current.catalogue.generated),
        current.sha256,
    )
    return current


def catalogue_source() -> CatalogueSource:
    """The catalogue in use (:func:`use_catalogue_file`) and its file."""
    global _current, _checked
    current = _current
    if current is None:
        _lock.acquire()
    elif not _path or time.monotonic() - _checked < CATALOGUE_RECHECK_S:
        return current
    elif not _lock.acquire(blocking=False):
        # Another thread is checking the file: keep the current catalogue.
        return current
    try:
        current = _reload(_current)
        _current = current
        _checked = time.monotonic()
        return current
    finally:
        _lock.release()


def default_catalogue() -> ActCatalogue:
    """The catalogue :func:`find_act`, the citation parser, the statute
    store and the importer read: the curated acts, then the generated ones
    by SR number (see :func:`use_catalogue_file`)."""
    return catalogue_source().catalogue


def find_act(name_or_sr: str | None) -> FedlexAct | None:
    """Find a catalogue act by abbreviation (any language) or SR number.

    ``"CPP"``, ``"StPO"``, ``"cpp"``, ``"312.0"`` and ``"RS 312.0"`` all
    return the Criminal Procedure Code; a generated abbreviation is found
    only as written. Returns ``None`` for anything that is not in the
    catalogue and for an abbreviation the catalogue does not resolve
    (:meth:`ActCatalogue.ambiguous`).
    """
    return default_catalogue().find(name_or_sr)


def ambiguous_abbreviation(name: str | None) -> bool:
    """Whether ``name`` names several acts or is withheld; see
    :meth:`ActCatalogue.ambiguous`."""
    return default_catalogue().ambiguous(name)
