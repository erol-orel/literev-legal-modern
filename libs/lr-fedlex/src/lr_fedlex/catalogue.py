"""Catalogue of the federal acts indexed from Fedlex.

Each :class:`FedlexAct` carries the act's number in the Classified Compilation
(SR / RS), its ELI path on Fedlex, and its official abbreviation and short title
in French, German and Italian. SR numbers, ELI paths and abbreviations were
checked against the Fedlex SPARQL endpoint (``jolux:titleShort`` of the act in
force); titles are the official titles without the enactment date.

``aliases`` lists other abbreviations lawyers use for the same act: former names
of the act (``LEtr`` / ``AuG`` for the LEI), common forms without an official
abbreviation (``Pacte ONU II``) and English forms (``ECHR``).

Lookups ignore case, dots, spaces, hyphens and apostrophes, so ``cst``,
``Cst.`` and ``CST`` all find the Federal Constitution.
"""

from __future__ import annotations

import re

from dataclasses import dataclass

__all__ = [
    "CATALOGUE",
    "FEDLEX_BASE_URL",
    "LANGUAGES",
    "FedlexAct",
    "find_act",
    "normalize_act_key",
]

LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
FEDLEX_BASE_URL = "https://www.fedlex.admin.ch"

_SR_RE = re.compile(r"(?:(?:RS|SR)\s*)?(\d+(?:\.\d+)*)", re.IGNORECASE)
_KEY_STRIP_RE = re.compile(r"[\s.\-'\u2019]+")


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

    A citation in a decision taken before ``replaced_on`` may refer to the
    repealed act's numbering (the 1992 LPD before 2023-09-01, the 1874
    Constitution before 2000) or, for an act that had no federal
    predecessor of the same name (CPP, CPC), to a cantonal code; see
    :meth:`predates`.
    """

    sr: str
    eli: str
    abbreviations: tuple[tuple[str, str], ...]
    titles: tuple[tuple[str, str], ...]
    aliases: tuple[str, ...] = ()
    replaced_on: str = ""
    previous_eli: str = ""

    def abbreviation(self, lang: str) -> str:
        """Abbreviation in ``lang`` (French when ``lang`` is unknown)."""
        return _pick(self.abbreviations, lang)

    def title(self, lang: str) -> str:
        """Short title in ``lang`` (French when ``lang`` is unknown)."""
        return _pick(self.titles, lang)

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
    values = dict(pairs)
    return values.get(lang) or values.get(LANGUAGES[0], "")


def _act(
    sr: str,
    eli: str,
    *,
    fr: tuple[str, str],
    de: tuple[str, str],
    it: tuple[str, str],
    aliases: tuple[str, ...] = (),
    replaced: tuple[str, str] = ("", ""),
) -> FedlexAct:
    return FedlexAct(
        sr=sr,
        eli=eli,
        abbreviations=(("fr", fr[0]), ("de", de[0]), ("it", it[0])),
        titles=(("fr", fr[1]), ("de", de[1]), ("it", it[1])),
        aliases=aliases,
        replaced_on=replaced[0],
        previous_eli=replaced[1],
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
)


def normalize_act_key(name: str) -> str:
    """Lookup key for an abbreviation: case-, dot- and space-insensitive."""
    return _KEY_STRIP_RE.sub("", name.casefold())


def _build_indexes() -> tuple[dict[str, FedlexAct], dict[str, FedlexAct]]:
    by_key: dict[str, FedlexAct] = {}
    by_sr: dict[str, FedlexAct] = {}
    for act in CATALOGUE:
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
    return by_key, by_sr


_BY_KEY, _BY_SR = _build_indexes()


def find_act(name_or_sr: str | None) -> FedlexAct | None:
    """Find a catalogue act by abbreviation (any language) or SR number.

    ``"CPP"``, ``"StPO"``, ``"cpp"``, ``"312.0"`` and ``"RS 312.0"`` all
    return the Criminal Procedure Code. Returns ``None`` for anything that is
    not in the catalogue.
    """
    if not name_or_sr:
        return None
    text = str(name_or_sr).strip()
    if not text:
        return None
    sr_match = _SR_RE.fullmatch(text)
    if sr_match:
        return _BY_SR.get(sr_match.group(1))
    return _BY_KEY.get(normalize_act_key(text))
