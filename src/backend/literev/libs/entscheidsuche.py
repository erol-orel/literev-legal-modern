"""Map entscheidsuche.ch decisions into the app's Elasticsearch schema.

`entscheidsuche.ch <https://entscheidsuche.ch>`_ is a Swiss non-profit
open-data portal aggregating published decisions from courts at every level, in
German, French and Italian. Its public search endpoint
(:data:`DEFAULT_SOURCE_URL`) is an Elasticsearch 8 proxy that accepts ``POST
/_search`` only: no scroll, so the importer pages with ``search_after``. The
same endpoint also serves millions of embedding chunks, so every query must be
limited to the decision indexes (:data:`DECISION_INDEX_PREFIX`).

Confirmed live schema (November 2026) of a decision ``_source``::

    {
      "id":        "CH_BGer_006_6B-1374-2021_2023-01-18",
      "date":      "2023-01-18",
      "canton":    "CH",
      "hierarchy": ["CH", "CH_BGer", "CH_BGer_006"],
      "reference": ["6B_1374/2021"],
      "abstract":  {"de": "...", "fr": "...", "it": "..."},
      "title":     {"de": "...", "fr": "...", "it": "..."},
      "meta":      {"de": "...", "fr": "...", "it": "..."},
      "attachment": {
        "language":       "fr",
        "content_type":   "text/html; charset=UTF-8",
        "content_url":    "https://www.entscheidsuche.ch/docs/CH_BGer/....html",
        "content_length": 13958,
        "content":        "<extracted text, cut at 100,000 characters>"
      }
    }

``hierarchy`` is ``[canton, court, chamber]``; a court is identified by
``hierarchy[1]`` (e.g. ``CH_BGer``, ``ZH_OG``). The registered courts are
:data:`FEDERAL_COURTS` and :data:`CANTONAL_COURTS`; the registered bodies that
are not courts are :data:`ADMINISTRATIVE_BODIES` (governments and
administrative authorities, level ``administrative``) and
:data:`ARBITRAL_TRIBUNALS` (the Swiss sports tribunals, level
``arbitration``). Each imports into the Elasticsearch index named after its
source key (``literev.libs.sources``). Bodies published on entscheidsuche.ch
but deliberately not registered are listed with the reason in
:data:`UNREGISTERED_CODES`.

Data quirks handled here, all verified against the live data:

* Records without usable text (scanned PDFs, empty placeholders) carry a
  near-empty ``attachment.content`` and a bogus language (``lt``, ``sl``...);
  they are skipped.
* ``attachment.language`` outside de/fr/it (or missing, as for Obwalden) is
  re-detected from the text.
* Dates: undated records have an id ending in ``_nodate`` (or
  ``_0000-00-00``) and the placeholder date ``2021-01-01`` or none; records
  whose upstream date is a 1 January (a public holiday) only carry their year
  (ATF and TPF volumes, Thurgau's yearbooks). The decision date is read from
  the text (``Urteil vom 16. September 2014``, ``Obergericht, 9. März 2005``,
  ``6B_478/2016 du 8 juin 2017``); when only the year is known it goes to
  ``decision_year`` and ``decision_date`` stays empty (see
  :func:`decision_date`).
* Some courts file several bodies under one code: Valais (cantonal court,
  district courts, tax appeal commission and labour court all under
  ``VS_BZG``) and Appenzell Ausserrhoden (court and government decisions of
  the ARGVP collection under ``AR_KG``) are split by the first word of
  ``meta`` (``KGVS``, ``TDSIO``, ``KRK``, ``OG``, ``Verwaltung``...).
* Some bodies record no case number in ``reference``: the Federal Council a
  web page path, the competition commission, the data protection
  commissioner and two Aargau collections a subject line, the JAAC/VPB an
  archive number. Their number is read from the text when it states one
  (``Untersuchung 22-0429``, ``2016.8 (S. 62-70)``, ``(EBVU 21.108)``), and
  the others are cited by authority and date (see :func:`citation`).
* Text cleaning (site navigation, PDF settings, neighbouring collection
  entries) lives in :mod:`literev.libs.entscheidsuche_text`.

This module is pure and unit-tested; the network paging, the full-text
downloads and the indexing live in the ``import_entscheidsuche`` management
command.
"""

from __future__ import annotations

import collections
import datetime
import html
import re

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from rapidfuzz import fuzz

from literev.libs.entscheidsuche_text import (
    has_usable_text,
    is_truncated,
    repair_mojibake,
    strip_pdf_settings,
    strip_site_chrome,
    trim_collection_entry,
    trim_neuchatel_appendix,
    trim_numbered_entry,
    trim_zurich_digest,
)
from literev.libs.sources import SOURCES_BY_KEY
from lr_legal import find_decision_number
from lr_research.citations import published_from
from lr_research.references import find_references

SUPPORTED_LANGUAGES: tuple[str, ...] = ("de", "fr", "it")

# Public Elasticsearch proxy of entscheidsuche.ch (POST ``/_search`` only).
DEFAULT_SOURCE_URL = "https://entscheidsuche.ch/_search_KI.php/elasticsearch"
# Decision indexes on that endpoint (one per scraper, e.g.
# ``entscheidsuche.v2-ch_bger``); everything else is embedding chunks.
DECISION_INDEX_PREFIX = "entscheidsuche.v2-"
# Placeholder date of undated records upstream.
UNDATED_PLACEHOLDER = "2021-01-01"

# Fields of a decision that :func:`map_hit` reads; requesting only these keeps
# the import payload small.
SOURCE_FIELDS: tuple[str, ...] = (
    "id",
    "date",
    "canton",
    "hierarchy",
    "reference",
    "abstract",
    "title",
    "meta",
    "attachment.language",
    "attachment.content",
    "attachment.content_url",
    "attachment.content_type",
    "attachment.content_length",
    "scrapedate",
)

CitationStyle = Literal[
    "case_number",
    "federal_court",
    "leading_decision",
    "jaac",
    "competition",
    "dated",
    "geneva",
]

#: The series each Geneva court numbers its decisions in, per entscheidsuche
#: ``hierarchy`` code (chamber, else court), as the headers of the published
#: decisions show them (December 2026): ``C/4866/2025 ACJC/1352/2025``,
#: ``A/4561/2025-CS DCSO/868/26``, ``A/1963/2020 ICC/IFD JTAPI/323/2021``.
#: The Chambre des prud'hommes' rulings were ``CAPH`` until 2024 and are
#: ``ACJC`` since; the Chambre pénale d'appel et de révision also issues
#: ordinances (``OARP``). The Tribunal pénal's judgments carry no number in
#: their header.
GENEVA_SERIES: dict[str, tuple[str, ...]] = {
    "GE_CJ_001": ("ACJC",),
    "GE_CJ_002": ("ACJC",),
    "GE_CJ_003": ("ACJC", "CAPH"),
    "GE_CJ_004": ("ACJC",),
    "GE_CJ_005": ("DAAJ",),
    "GE_CJ_006": ("DAS",),
    "GE_CJ_007": ("DCSO",),
    "GE_CJ_008": ("ATAX",),
    "GE_CJ_009": ("AARP", "OARP"),
    "GE_CJ_010": ("ACJP",),
    "GE_CJ_011": ("ACPR",),
    "GE_CJ_012": ("OCA",),
    "GE_CJ_013": ("ATA",),
    "GE_CJ_014": ("ATAS",),
    "GE_CJ_015": ("ACST",),
    "GE_TAPI": ("JTAPI",),
    "GE_CAPJ": ("ACAPJ",),
}


@dataclass(frozen=True, slots=True)
class CourtSelector:
    """Which entscheidsuche records belong to a court.

    Parameters
    ----------
    code
        entscheidsuche ``hierarchy`` code, at court (``ZH_OG``) or chamber
        (``GE_CJ_014``) level.
    meta
        When set, only records whose ``meta`` starts with one of these words
        (case-insensitive); a trailing ``*`` matches a prefix (``TD*`` for
        ``TDSIO``, ``TDMAR``...).
    """

    code: str
    meta: tuple[str, ...] = ()

    def matches(self, source: dict[str, Any]) -> bool:
        """Return whether the record ``source`` is selected."""
        if self.code not in _hierarchy(source):
            return False
        if not self.meta:
            return True
        return any(
            _word_matches(word, pattern)
            for word in _meta_first_words(source)
            for pattern in self.meta
        )

    def es_filter(self) -> dict[str, Any]:
        """Return the Elasticsearch clause selecting the same records."""
        clause: dict[str, Any] = {
            "filter": [{"term": {"hierarchy": self.code}}]
        }
        if self.meta:
            clause["filter"].append(
                {
                    "bool": {
                        "should": [
                            _first_word_query(f"meta.{lang}", pattern)
                            for lang in SUPPORTED_LANGUAGES
                            for pattern in self.meta
                        ],
                        "minimum_should_match": 1,
                    }
                }
            )
        return {"bool": clause}


@dataclass(frozen=True, slots=True)
class EntscheidsucheCourt:
    """One registered court, imported into the index named ``source``.

    Parameters
    ----------
    source
        Source key from ``literev.libs.sources`` (also the index name).
    selectors
        The records that make up the court (any selector may match).
    name
        Court name for the ``court`` field. Empty means the registry label
        after its ``"<canton> — "`` prefix.
    excluded_codes
        ``hierarchy`` codes (usually chambers) left out of the court.
    citation_style
        How :func:`citation` writes the reference: as recorded
        (``case_number``), as a Federal Supreme Court case number
        (``federal_court``), as an ATF/BGE/DTF reference
        (``leading_decision``), as a JAAC/VPB/GAAC number (``jaac``), as a
        competition commission file number (``competition``), by authority
        and date for a body that records no case number (``dated``), or, for
        a Geneva court, by the decision number its header gives
        (``ATAS/1030/2014``, see :data:`GENEVA_SERIES`), else as recorded
        (``geneva``).
    collection
        Whether the court's records are entries of a printed collection
        whose texts are page slices (see
        :func:`~literev.libs.entscheidsuche_text.trim_collection_entry`).
    authorities
        ``(chamber code, name)`` pairs naming the authority that decided,
        for a collection of several authorities (the JAAC/VPB); other
        records take :attr:`court_name`.
    number_pattern
        For the ``jaac``, ``competition`` and ``dated`` styles: a regular
        expression whose first group is the case number, searched in the
        head of the text.
    citation_name
        Short name of the authority in a ``dated`` citation (``PFPDT``);
        empty means :attr:`court_name`.
    """

    source: str
    selectors: tuple[CourtSelector, ...]
    name: str = ""
    excluded_codes: tuple[str, ...] = ()
    citation_style: CitationStyle = "case_number"
    collection: bool = False
    authorities: tuple[tuple[str, str], ...] = ()
    number_pattern: str = ""
    citation_name: str = ""

    @property
    def codes(self) -> tuple[str, ...]:
        """The ``hierarchy`` codes the court reads from, in order."""
        return tuple(dict.fromkeys(s.code for s in self.selectors))

    @property
    def court_name(self) -> str:
        """Court name shown to users (``court`` field)."""
        if self.name:
            return self.name
        label = SOURCES_BY_KEY[self.source].label
        return label.split(" — ", 1)[-1]

    def name_for(self, source: dict[str, Any]) -> str:
        """Name of the authority that took the record ``source``."""
        codes = _hierarchy(source)
        for code, name in self.authorities:
            if code in codes:
                return name
        return self.court_name

    def matches(self, source: dict[str, Any]) -> bool:
        """Return whether the record ``source`` belongs to this court."""
        if any(code in _hierarchy(source) for code in self.excluded_codes):
            return False
        return any(selector.matches(source) for selector in self.selectors)

    def es_filter(self) -> dict[str, Any]:
        """Return the Elasticsearch clause selecting this court's records."""
        clause: dict[str, Any] = {
            "should": [selector.es_filter() for selector in self.selectors],
            "minimum_should_match": 1,
        }
        if self.excluded_codes:
            clause["must_not"] = [
                {"terms": {"hierarchy": list(self.excluded_codes)}}
            ]
        return {"bool": clause}


@dataclass(frozen=True, slots=True)
class DecisionDate:
    """When a decision was taken, as precisely as it is known.

    ``day`` is the ISO date when the day is known; ``year`` is set whenever
    the year is known, with or without the day.
    """

    day: str | None
    year: int | None


def _court(code: str) -> EntscheidsucheCourt:
    """A cantonal court read from one ``hierarchy[1]`` code."""
    return EntscheidsucheCourt(code.lower(), (CourtSelector(code),))


FEDERAL_COURTS: tuple[EntscheidsucheCourt, ...] = (
    EntscheidsucheCourt(
        "bundesgericht",
        (CourtSelector("CH_BGer"),),
        name="Tribunal fédéral",
        citation_style="federal_court",
    ),
    # The leading decisions. Chamber CH_BGE_012 holds the European Court of
    # Human Rights judgments concerning Switzerland; they belong to the
    # international `echr` source (HUDOC), not to the ATF series.
    EntscheidsucheCourt(
        "atf",
        (CourtSelector("CH_BGE"),),
        name="Tribunal fédéral",
        excluded_codes=("CH_BGE_012",),
        citation_style="leading_decision",
    ),
    # Leading decisions 1875-1953, digitised by the University of Bern.
    EntscheidsucheCourt(
        "atf_avant_1954",
        (CourtSelector("CH_BGB"),),
        name="Tribunal fédéral",
        citation_style="leading_decision",
        collection=True,
    ),
    EntscheidsucheCourt(
        "bundesverwaltungsgericht",
        (CourtSelector("CH_BVGE"),),
        name="Tribunal administratif fédéral",
    ),
    EntscheidsucheCourt(
        "bundesstrafgericht",
        (CourtSelector("CH_BSTG"),),
        name="Tribunal pénal fédéral",
    ),
    EntscheidsucheCourt(
        "bundespatentgericht",
        (CourtSelector("CH_PATG"),),
        name="Tribunal fédéral des brevets",
    ),
    EntscheidsucheCourt(
        "militaerkassationsgericht",
        (CourtSelector("CH_MKG"),),
        name="Tribunal militaire de cassation",
    ),
)

# Every cantonal court with published decisions (live hierarchy aggregation,
# November 2026), one source per ``hierarchy[1]`` code; see
# docs/federal-court-integration.md for the rule and the exceptions.
CANTONAL_COURTS: tuple[EntscheidsucheCourt, ...] = (
    # AG_JL (Justizleitung) holds one AGVE entry of the Obergericht's
    # administrative commission.
    EntscheidsucheCourt(
        "ag_og", (CourtSelector("AG_OG"), CourtSelector("AG_JL"))
    ),
    *(
        _court(code)
        for code in (
            "AG_SVWG",
            "AG_JG",
            "AG_AK",
            "AG_AUK",
            "AI_BZG",
            "BE_OG",
            "BE_VG",
            "BE_SRK",
            "BE_AK",
            "BL_KG",
            "BL_SG",
            "BL_EG",
            "BL_ZMG",
            "BS_APG",
            "BS_SVG",
            "FR_TC",
            "GE_TP",
            "GL_OG",
            "GL_VG",
            "GL_KG",
            "GR_KG",
            "GR_VG",
            "JU_TC",
            "JU_TPI",
            "LU_KG",
            "LU_OG",
            "LU_VWG",
            "LU_BZG",
            "LU_SA",
            "LU_AUK",
            "NE_TC",
            "NE_TR",
            "NE_ARA",
            "NE_ASL",
            "NE_ASS",
            "NE_ATS",
            "NE_CA",
            "NE_CN",
            "NW_OG",
            "SG_KG",
            "SG_HG",
            "SG_VG",
            "SG_VSG",
            "SG_VWEK",
            "SG_ABSK",
            "SH_OG",
            "SO_OG",
            "SO_VG",
            "SO_VSG",
            "SO_STG",
            "SO_SK",
            "SZ_KG",
            "SZ_VG",
            "TG_OG",
            "TI_TRAC",
            "TI_TRAP",
            "TI_CARP",
            "TI_CRP",
            "TI_TPC",
            "TI_PP",
            "TI_GIAR",
            "TI_TCA",
            "TI_TCAS",
            "TI_CATI",
            "TI_TE",
            "TI_TRPI",
            "UR_OG",
            "VD_TC",
            "VD_TN",
            "ZG_OG",
            "ZG_VG",
            "ZH_OG",
            "ZH_VG",
            "ZH_SVG",
            "ZH_HG",
            "ZH_KSG",
            "ZH_BK",
            "ZH_SRK",
            "ZH_BRK",
        )
    ),
    # The ARGVP collection (AR_KG_005) mixes decisions of the Obergericht
    # (meta "OG"), of the Kantonsgericht ("KG") and of the government
    # ("Verwaltung", the administrative source ar_vb).
    EntscheidsucheCourt(
        "ar_og",
        (CourtSelector("AR_OG"), CourtSelector("AR_KG", meta=("OG",))),
    ),
    EntscheidsucheCourt("ar_kg", (CourtSelector("AR_KG", meta=("KG",)),)),
    # Geneva courts cited by their decision number. The Cour de justice's
    # chambers 014 (ATAS) and 015 (ACST) are also in chambre_administrative's
    # export (collections atas and cst): the copies are merged at search time
    # by that number. The other chambers feed the chambre_* sources
    # (update_geneva_chambers).
    *(
        EntscheidsucheCourt(
            code.lower(), (CourtSelector(code),), citation_style="geneva"
        )
        for code in ("GE_CJ_014", "GE_CJ_015", "GE_TAPI", "GE_CAPJ")
    ),
    # entscheidsuche files every Valais decision under VS_BZG (chamber 999);
    # the body is the first word of `meta`: KGVS (cantonal court), TD*/BG*
    # (district courts: TDSIO, TDMAR, BGVIS...), KRK (tax appeal
    # commission), TRA (labour court).
    EntscheidsucheCourt(
        "vs_tc",
        (CourtSelector("VS_TC"), CourtSelector("VS_BZG", meta=("KGVS",))),
    ),
    EntscheidsucheCourt(
        "vs_bzg", (CourtSelector("VS_BZG", meta=("TD*", "BG*")),)
    ),
    EntscheidsucheCourt(
        "vs_srk",
        (CourtSelector("VS_SRK"), CourtSelector("VS_BZG", meta=("KRK",))),
    ),
    EntscheidsucheCourt(
        "vs_ag",
        (CourtSelector("VS_AG"), CourtSelector("VS_BZG", meta=("TRA",))),
    ),
)

# The authorities of the JAAC/VPB collection (CH_VB), by chamber code.
_JAAC_AUTHORITIES: tuple[tuple[str, str], ...] = (
    ("CH_VB_001", "Secrétariat d'État à l'éducation et à la recherche"),
    ("CH_VB_002", "Département fédéral de justice et police"),
    ("CH_VB_003", "Office fédéral de la justice"),
    ("CH_VB_004", "Chancellerie fédérale, section du droit"),
    ("CH_VB_005", "Département fédéral des finances"),
    ("CH_VB_006", "DFAE, Direction du droit international public"),
    ("CH_VB_007", "Commission de recours interne des EPF"),
    ("CH_VB_008", "Conseil fédéral"),
    ("CH_VB_009", "Commission de recours du DDPS"),
    (
        "CH_VB_010",
        "Autorité indépendante d'examen des plaintes en matière de "
        "radio-télévision",
    ),
    (
        "CH_VB_011",
        "Commission de recours en matière d'infrastructures et "
        "d'environnement",
    ),
    (
        "CH_VB_012",
        "Commission fédérale de recours en matière de personnel fédéral",
    ),
    (
        "CH_VB_014",
        "Commission fédérale de la protection des données et de la "
        "transparence",
    ),
    (
        "CH_VB_015",
        "Commission fédérale de recours en matière de contributions",
    ),
    ("CH_VB_016", "Commission fédérale de recours en matière de douanes"),
    (
        "CH_VB_017",
        "Commission fédérale de recours en matière de marchés publics",
    ),
    (
        "CH_VB_018",
        "Commission fédérale de recours en matière de produits thérapeutiques",
    ),
    ("CH_VB_019", "Commission suisse de recours en matière d'asile"),
    (
        "CH_VB_020",
        "Commission fédérale de recours en matière de responsabilité de "
        "l'État",
    ),
    ("CH_VB_022", "Commission de recours du Tribunal fédéral"),
    ("CH_VB_023", "Commission de recours en matière de protection civile"),
    ("CH_VB_024", "Commission fédérale de recours en matière d'alcool"),
    (
        "CH_VB_025",
        "Commission fédérale de recours en matière d'encouragement de la "
        "recherche",
    ),
    (
        "CH_VB_026",
        "Commission fédérale de recours pour la formation des professions "
        "médicales",
    ),
    (
        "CH_VB_028",
        "Commission de recours du Département fédéral de l'économie",
    ),
    (
        "CH_VB_029",
        "Commission fédérale de recours en matière d'assurance-accidents",
    ),
    ("CH_VB_030", "Service de recours du DETEC"),
    ("CH_VB_031", "Commission suisse de recours en matière d'asile"),
    ("CH_VB_032", "Commission fédérale de la communication"),
    (
        "CH_VB_033",
        "Autorité de contrôle en matière de lutte contre le blanchiment "
        "d'argent",
    ),
    ("CH_VB_034", "Ministère public de la Confédération"),
    ("CH_VB_035", "Conseil national"),
)

# Governments and administrative authorities that publish decisions on
# appeal or their practice (level ``administrative``): not courts, so their
# decisions are practice, never case law. One source per ``hierarchy[1]``
# code, keyed like the courts, except the federal ones and Appenzell
# Ausserrhoden's government (``ar_vb``, split from the ARGVP collection).
ADMINISTRATIVE_BODIES: tuple[EntscheidsucheCourt, ...] = (
    EntscheidsucheCourt(
        "ch_br",
        (CourtSelector("CH_BR"),),
        name="Conseil fédéral",
        citation_style="dated",
    ),
    # The JAAC/VPB, 1987-2017: opinions and decisions of the federal
    # administration and of the former federal appeal commissions. Left
    # out: the ECtHR judgments (CH_VB_013, in the echr source), the views of
    # the UN Committee against Torture (CH_VB_021) and two cantonal court
    # decisions (CH_VB_027), none of them Swiss administrative practice.
    EntscheidsucheCourt(
        "ch_vb",
        (CourtSelector("CH_VB"),),
        name="Autorités administratives de la Confédération",
        excluded_codes=("CH_VB_013", "CH_VB_021", "CH_VB_027"),
        citation_style="jaac",
        authorities=_JAAC_AUTHORITIES,
        # The issue's entry number: "2016.8 (S. 62-70)", "2008.23 (p. 296".
        number_pattern=r"^[ \t]*((?:19|20)\d{2}\.\d{1,3})[ \t]*\((?:S|p)\.",
    ),
    # Recommendations and final reports; the court rulings on them
    # (CH_EDÖB_002, "Weiterzüge") are the courts' own decisions.
    EntscheidsucheCourt(
        "ch_edoeb",
        (CourtSelector("CH_EDÖB"),),
        name="Préposé fédéral à la protection des données et à la "
        "transparence",
        excluded_codes=("CH_EDÖB_002",),
        citation_style="dated",
        citation_name="PFPDT",
    ),
    EntscheidsucheCourt(
        "ch_wbk",
        (CourtSelector("CH_WBK"),),
        name="Commission de la concurrence",
        citation_style="competition",
        citation_name="COMCO",
        # The file number: "Untersuchung 22-0429", "54-0706: Vereinbarung".
        number_pattern=r"(?<![\d/.-])(\d{2}-\d{4})(?![\d/])",
    ),
    _court("AG_RR"),
    _court("AG_VB"),
    _court("AG_BV"),
    # Extracts of decisions on building law (mostly of the building
    # department, some of the government), titled by subject; the heading
    # closes with the decision's number: "Aus dem Entscheid des Departements
    # Bau, Verkehr und Umwelt vom 20. August 2021 (EBVU 21.108)".
    EntscheidsucheCourt(
        "ag_bg",
        (CourtSelector("AG_BG"),),
        citation_style="dated",
        citation_name="Argovie, droit de la construction",
        number_pattern=(
            r"Aus\s+de[mr]\s+(?:Entscheid|Urteil|Beschluss|Verfügung)"
            r"[^()]{0,200}\(([A-Z]{2,}[\s\d./-]*\d)\)"
        ),
    ),
    # Department rulings and administrative court judgments on land register
    # fees, titled by subject.
    EntscheidsucheCourt(
        "ag_gb",
        (CourtSelector("AG_GB"),),
        citation_style="dated",
        citation_name="Argovie, registre foncier et notariat",
    ),
    EntscheidsucheCourt(
        "ar_vb", (CourtSelector("AR_KG", meta=("Verwaltung",)),)
    ),
    _court("BE_VB"),
    _court("LU_RR"),
    _court("LU_BKD"),
    _court("LU_GSD"),
    _court("LU_JSD"),
    _court("LU_AVW"),
    _court("SG_DEP"),
)

# Swiss Olympic's sports tribunals (level ``arbitration``): private bodies
# whose awards are appealed to the Court of Arbitration for Sport, not state
# courts. The Swiss Sport Tribunal replaced the Disciplinary Chamber in 2024.
ARBITRAL_TRIBUNALS: tuple[EntscheidsucheCourt, ...] = (
    _court("TA_SST"),
    _court("TA_DZK"),
)

ALL_COURTS: tuple[EntscheidsucheCourt, ...] = (
    *FEDERAL_COURTS,
    *CANTONAL_COURTS,
    *ADMINISTRATIVE_BODIES,
    *ARBITRAL_TRIBUNALS,
)
COURTS_BY_SOURCE: dict[str, EntscheidsucheCourt] = {
    court.source: court for court in ALL_COURTS
}

_UPLOAD = "user uploads of mixed origin, without a reliable court"
_ABSTRACTS = (
    "abstracts only, cut at 250 characters: no decision text on "
    "entscheidsuche, whose copy of the original is empty"
)

# entscheidsuche ``hierarchy[1]`` codes with documents that are deliberately
# not registered, with the reason. Together with the registered courts and
# bodies this covers every code of the live hierarchy aggregation.
UNREGISTERED_CODES: dict[str, str] = {
    "GE_CJ": (
        "chambers 001-004, 006, 007, 009, 011 and 013 feed the chambre_* "
        "Geneva sources (manage.py update_geneva_chambers); 005 (legal aid) "
        "and the former chambers 008, 010 and 012 are in no source; "
        "GE_CJ_014 and GE_CJ_015 are registered separately"
    ),
    "AI_XX": "annual reports: each record is a whole volume of decisions",
    "OW_OG": _ABSTRACTS,
    "OW_VB": _ABSTRACTS,
    "OW_VG": _ABSTRACTS,
    "ZH_SOBE": "two unidentified records without a case number",
    "VD_SR": "one record without decision text (a 150-character stub)",
    **{
        f"{canton}_UPL": _UPLOAD
        for canton in (
            "CH",
            "AG",
            "AR",
            "BE",
            "FR",
            "LU",
            "OW",
            "SH",
            "TG",
            "VD",
            "VS",
            "ZG",
            "ZH",
        )
    },
}

# Volume 1 of the leading decisions (ATF/BGE/DTF) is 1875.
_LEADING_DECISION_FIRST_YEAR = 1874
_LEADING_DECISION_PREFIX = {"fr": "ATF", "de": "BGE", "it": "DTF"}
_LEADING_DECISION_RE = re.compile(
    r"(?:BGE|ATF|DTF)\s+(\d{1,3})\s+(Ia|Ib|IA|IB|I|II|III|IV|V)\s+(\d{1,4})"
)
# Federal Supreme Court case numbers as entscheidsuche records them.
_BGER_CURRENT_RE = re.compile(r"(\d{1,2}[A-Z])[ _](\d+)/(\d{4})")
_BGER_BEFORE_2007_RE = re.compile(r"(\d{1,2}[A-Z])[-.](\d+)/(\d{4})")
_EVG_RE = re.compile(r"([A-Z]{1,2})[ _](\d+)/(\d{4})")
# ARGVP entries are numbered within the collection: "ARGVP 1988 3009".
_ARGVP_RE = re.compile(r"^ARGVP (?:18|19|20)\d{2} (\d{3,5})$")
# JAAC/VPB/GAAC numbers: "JAAC 64.92" (volume.entry), "VPB 2016.8".
_JAAC_RE = re.compile(r"(?:JAAC|VPB|GAAC)\s+(\d{2,4}\.\d{1,3})")
_JAAC_PREFIX = {"fr": "JAAC", "de": "VPB", "it": "GAAC"}
_COMPETITION_PREFIX = {"fr": "COMCO", "de": "WEKO", "it": "COMCO"}
# Characters of the text searched for a case number (number_pattern).
_NUMBER_HEAD_CHARS = 2500
_FRENCH_MONTHS: tuple[str, ...] = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
_TAG_RE = re.compile(r"<[^>]+>")
_ABSTRACT_HEADER_RE = re.compile(r"^\s*(?:Regeste|Regesto|Résumé)\b\s*:?")
_TRANSLATION_NOTE_RE = re.compile(
    r"(?:Diese Zusammenfassung existiert nur auf|"
    r"Questo riassunto esiste solo in|"
    r"Ce résumé existe uniquement en)\s+\w+\.?",
    re.IGNORECASE,
)
_SEGMENT_SPLIT_RE = re.compile(r"\s*;;\s*|\s+\|\s+")
# Scraper debris found in abstracts (Graubünden's PKG entries).
_JUNK_SEGMENT_RE = re.compile(
    r"java\.util\.|\\x3C|siehe PKG-Dokument"
    r"|^Praxis (?:des )?(?:Kantons|Verwaltungs)gericht\w*$",
    re.IGNORECASE,
)
# A list of provisions such as Geneva's "CP.139; CP.146; LMDPu10".
_PROVISION_RE = re.compile(r"[A-Z][A-Za-z]{0,10}\.?\d+[A-Za-z0-9.]*")
# A segment that only names the decision type ("Arrêt de la Chambre pénale du
# Tribunal cantonal", "Urteil des I. Verwaltungsgerichtshofes").
_HEADING_SEGMENT_RE = re.compile(
    r"^(?:Arrêt|Jugement|Décision|Ordonnance|Urteil|Entscheid|Beschluss"
    r"|Sentenza|Decisione)\s+(?:de|des|du|der|della|del|dell['\u2019])\b",
    re.IGNORECASE,
)
_SUBJECT_HEADING_RE = re.compile(
    r"^\s*(?:Objet|Gegenstand|Oggetto)\s*(?::\s*(?P<inline>.*\S))?\s*$"
)
_SUBJECT_LEAD_RE = re.compile(
    r"^\s*(?:betreffend|concernant|concernente)\s+(?P<subject>\S.*?)\s*$",
    re.IGNORECASE,
)
_SUBJECT_PARENTHESES_RE = re.compile(r"^\s*\((?P<subject>[^()]{8,250})\)\s*$")
_TITLE_MAX_CHARS = 200
_WORD_RE = re.compile(r"[^\W\d_]{3}")
_SOFT_HYPHEN_RE = re.compile("\u00ad\\s*")
# An abstract segment this long that the text starts with is an excerpt
# (compared fuzzily: OCR variants of the same start differ slightly).
_EXCERPT_MIN_CHARS = 150
_EXCERPT_SIMILARITY = 85
# A sentence ends at ., ! or ? followed by an upper-case word ("al. 1",
# "let. c" and "Art. 215" do not end one), unless the period closes an
# abbreviation, an ordinal ("vom 21. März") or a Roman numeral ("II. Kammer").
_SENTENCE_END_RE = re.compile(r"[.!?]\s+(?=[A-ZÀ-ÖØ-Þ])")
_ABBREVIATIONS = frozenset(
    "art abs al let lit ziff ch cpv lett n nr no consid cons e s p ss ff "
    "seg segg vgl cf bzw resp etc dr me mme m i.v.m z.b u.a d.h i.s sog".split()
)
_ORDINAL_RE = re.compile(r"^(?:\d{1,2}|[IVXLC]+)$")
_MIN_SENTENCE_CHARS = 40

_MONTHS: dict[str, int] = {
    name: number
    for number, names in enumerate(
        (
            ("janvier", "januar", "jänner", "gennaio"),
            ("février", "fevrier", "februar", "febbraio"),
            ("mars", "märz", "marz", "marzo"),
            ("avril", "april", "aprile"),
            ("mai", "maggio"),
            ("juin", "juni", "giugno"),
            ("juillet", "juli", "luglio"),
            ("août", "aout", "august", "agosto"),
            ("septembre", "september", "settembre"),
            ("octobre", "oktober", "ottobre"),
            ("novembre", "november"),
            ("décembre", "decembre", "dezember", "dicembre"),
        ),
        start=1,
    )
    for name in names
}
_DATE = (
    r"(?:(?P<day>\d{1,2})(?:er|°|\.)?\s+(?P<month>[^\W\d_]+)\s+(?P<year>\d{4})"
    r"|(?P<nday>\d{1,2})\.(?P<nmonth>\d{1,2})\.(?P<nyear>\d{4}))"
)
# "du 8 juin 2017", "vom 7. Dezember 2018", "dell'11 gennaio 2019".
_PREPOSITION_DATE_RE = re.compile(
    r"(?:\b(?:du|vom|del)\s+|\bdell['\u2019]\s*)" + _DATE
)
# "Urteil vom 16. September 2014", "ENTSCHEID vom 2. Mai 2017", "Arrêt du
# 31 octobre 2025", "Entscheid des Verwaltungsgerichts VG.2021.168/E vom 27.
# Oktober 2021", "Zirkulationsbeschluss vom 8. Juni 2011".
_DECISION_DATE_RE = re.compile(
    r"(?i:\b\w*(?:urteil|urtheil|entscheid|beschluss|verfügung|arrêt"
    r"|jugement|décision|ordonnance|sentenza|decisione|decreto|ordinanza"
    r"|giudizio))\b[\s\S]{0,100}?(?:\b(?:vom|du|del)\s+|\bdell['\u2019]\s*)"
    + _DATE
)
# Thurgau yearbooks close with "Obergericht, 9. März 2005, ZR.2005.1".
_COURT_COMMA_DATE_RE = re.compile(
    r"\b[A-ZÄÖÜ][\wäöü-]*(?:gericht|präsidium|kommission)\w*,\s+" + _DATE
)
# The ARGVP collection closes an entry with "KGP 20.09.2005" or
# "OGer28.5.1913 (RBer 1912/13, S. 40)".
_ABBREVIATION_DATE_RE = re.compile(
    r"\b[A-Z][A-Za-z]{1,4}\s*(?P<nday>\d{1,2})\.(?P<nmonth>\d{1,2})\."
    r"(?P<nyear>\d{4})\b"
)
_HEAD_CHARS = 1500
_STRICT_HEAD_CHARS = 800
_TAIL_CHARS = 1200
# Without a known year only the closing line is trusted: earlier in the
# tail, dates of cited decisions abound.
_STRICT_TAIL_CHARS = 250
_FIRST_DECISION_YEAR = 1875


def _hierarchy(source: dict[str, Any]) -> list[str]:
    hierarchy = source.get("hierarchy")
    if isinstance(hierarchy, list):
        return [code for code in hierarchy if isinstance(code, str)]
    return []


def _meta_first_words(source: dict[str, Any]) -> set[str]:
    meta = source.get("meta")
    values = meta.values() if isinstance(meta, dict) else [meta]
    words = set()
    for value in values:
        if isinstance(value, str):
            found = re.findall(r"\w+", value)
            if found:
                words.add(found[0].lower())
    return words


def _word_matches(word: str, pattern: str) -> bool:
    pattern = pattern.lower()
    if pattern.endswith("*"):
        return word.startswith(pattern[:-1])
    return word == pattern


def _first_word_query(field: str, pattern: str) -> dict[str, Any]:
    """Match records whose ``field`` starts with ``pattern`` (see above)."""
    value = pattern.lower()
    if value.endswith("*"):
        span: dict[str, Any] = {
            "span_multi": {"match": {"prefix": {field: {"value": value[:-1]}}}}
        }
    else:
        span = {"span_term": {field: value}}
    return {"span_first": {"match": span, "end": 1}}


def court_for_record(source: dict[str, Any]) -> EntscheidsucheCourt | None:
    """Return the registered court a record belongs to, if any."""
    for court in ALL_COURTS:
        if court.matches(source):
            return court
    return None


def _attachment(source: dict[str, Any]) -> dict[str, Any]:
    """Return the attachment object (handling the list-valued variant)."""
    attachment = source.get("attachment")
    if isinstance(attachment, dict):
        return attachment
    if isinstance(attachment, list):
        for item in attachment:
            if isinstance(item, dict):
                return item
    return {}


def detect_language(source: dict[str, Any]) -> str:
    """Return the recorded decision language (``de``/``fr``/``it``) or ``''``.

    The language lives in ``attachment.language`` in the current schema; older
    feeds used a top-level ``Sprache``/``language`` field, still accepted here.
    Anything else (``lt``, ``sl``, ``en``...) returns ``''``.
    """
    attachment = _attachment(source)
    raw = (
        attachment.get("language")
        or source.get("Sprache")
        or source.get("language")
        or ""
    )
    if isinstance(raw, str):
        code = raw.strip().lower()[:2]
        if code in SUPPORTED_LANGUAGES:
            return code
    return ""


@lru_cache(maxsize=1)
def _language_detector() -> Any:
    from lingua import Language, LanguageDetectorBuilder

    # English stays a candidate so English text is not forced into de/fr/it.
    return LanguageDetectorBuilder.from_languages(
        Language.FRENCH, Language.GERMAN, Language.ITALIAN, Language.ENGLISH
    ).build()


def detect_text_language(text: str) -> str:
    """Detect ``de``/``fr``/``it`` from the decision text, else ``''``."""
    sample = " ".join(text[:4000].split())
    if not sample:
        return ""
    detected = _language_detector().detect_language_of(sample)
    if detected is None:
        return ""
    code = str(detected.iso_code_639_1.name).lower()
    return code if code in SUPPORTED_LANGUAGES else ""


def _clearly_other_language(text: str, lang: str) -> bool:
    """Whether a short text is, with high confidence, not in ``lang``."""
    if not lang or len(text.split()) < 2:
        return False
    values = _language_detector().compute_language_confidence_values(text)
    if not values:
        return False
    best = values[0]
    code = str(best.language.iso_code_639_1.name).lower()
    return code != lang and best.value >= 0.9


def resolve_language(source: dict[str, Any], text: str) -> str:
    """Return the recorded language, re-detected from ``text`` if unusable."""
    return detect_language(source) or detect_text_language(text)


def _first_str(*values: Any) -> str:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _localized(value: Any, lang: str) -> str:
    """Pick the ``lang`` entry from a ``{de,fr,it}`` dict, with fallbacks."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        ordered = [lang] if lang else []
        ordered += ["fr", "de", "it"]
        for key in ordered:
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return ""


def _abstract_segments(value: str) -> list[str]:
    """Strip markup, headings, notes and debris; split into segments."""
    text = html.unescape(_TAG_RE.sub(" ", value))
    text = _TRANSLATION_NOTE_RE.sub(" ", text)
    text = _ABSTRACT_HEADER_RE.sub("", text)
    segments: list[str] = []
    for segment in _SEGMENT_SPLIT_RE.split(text):
        cleaned = " ".join(segment.split())
        if (
            cleaned
            and cleaned not in segments
            and not _JUNK_SEGMENT_RE.search(cleaned)
        ):
            segments.append(cleaned)
    return segments


def _localized_abstract(source: dict[str, Any], lang: str) -> list[str]:
    """The abstract segments in ``lang``, falling back to fr/de/it."""
    value = source.get("abstract") or source.get("Abstract")
    if isinstance(value, str):
        return _abstract_segments(value)
    if not isinstance(value, dict):
        return []
    ordered = [lang] if lang else []
    ordered += ["fr", "de", "it"]
    for key in ordered:
        candidate = value.get(key)
        if isinstance(candidate, str):
            segments = _abstract_segments(candidate)
            if segments:
                return segments
    return []


def _provisions(segment: str) -> list[str] | None:
    """The provisions of a segment that is only a list of them, else None."""
    tokens = [token for token in re.split(r"[;,]\s*", segment) if token]
    if tokens and all(_PROVISION_RE.fullmatch(token) for token in tokens):
        return tokens
    return None


def _normalized(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.lower()).split())


def _summarize(
    segments: list[str], texts: tuple[str, ...], lang: str
) -> tuple[list[str], list[str]]:
    """Split abstract segments into summary segments and provisions.

    Dropped: long segments that only copy the start of one of ``texts``
    (the text before and after cleaning; Valais stores the first 500
    characters as abstract; a short heading that the text opens with, or a
    regeste the text quotes further down, is kept), and segments clearly
    written in another language than the decision (Fribourg's German
    keywords on French decisions).
    """
    starts = [_normalized(text[:1000]) for text in texts]
    summary: list[str] = []
    provisions: list[str] = []
    for segment in segments:
        listed = _provisions(segment)
        if listed is not None:
            for provision in listed:
                if provision not in provisions:
                    provisions.append(provision)
            continue
        prefix = _normalized(segment)[:120]
        if len(segment) >= _EXCERPT_MIN_CHARS and any(
            fuzz.ratio(prefix, start[: len(prefix)]) >= _EXCERPT_SIMILARITY
            for start in starts
        ):
            continue
        if _clearly_other_language(segment, lang):
            continue
        summary.append(segment)
    return summary, provisions


def _first_sentence(text: str) -> str:
    for match in _SENTENCE_END_RE.finditer(text):
        head = text[: match.start()]
        last_word = head.rsplit(None, 1)[-1] if head.strip() else ""
        if (
            len(head) < _MIN_SENTENCE_CHARS
            or last_word.lower() in _ABBREVIATIONS
            or _ORDINAL_RE.fullmatch(last_word)
        ):
            continue
        return text[: match.start() + 1]
    return text


def _shorten(text: str, limit: int = _TITLE_MAX_CHARS) -> str:
    """First sentence of ``text``, cut to ``limit`` characters.

    A regeste opens with its heading sentence (cited articles and subject:
    ``Art. 429 al. 1 let. c CPP; ...; indemnisation pour détention
    injustifiée.``), which makes the best subject line.
    """
    text = _first_sentence(text)
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    return text[: cut if cut > 0 else limit].rstrip(" ,;:.") + "…"


def _subject_from_text(text: str) -> str:
    """Return the subject line a decision states near its top.

    In order: the paragraph under an ``Objet`` / ``Gegenstand`` / ``Oggetto``
    heading (Federal Supreme Court), a ``betreffend …`` / ``concernant …``
    line (Zurich), or a line in parentheses (Valais:
    ``(contrat de travail ; résiliation abusive [art. 336 CO])``).
    """
    lines = text[:6000].splitlines()
    for index, line in enumerate(lines):
        match = _SUBJECT_HEADING_RE.match(line)
        if not match:
            continue
        if match.group("inline"):
            return match.group("inline").strip(" ,;")
        paragraph: list[str] = []
        for following in lines[index + 1 :]:
            stripped = following.strip()
            if not paragraph and not _WORD_RE.search(stripped):
                # Blank lines, or the case number of joined cases
                # ("6B_333/2025") above each subject.
                continue
            if stripped:
                paragraph.append(stripped)
            else:
                break
        return " ".join(" ".join(paragraph).split()).strip(" ,;")
    for pattern in (_SUBJECT_LEAD_RE, _SUBJECT_PARENTHESES_RE):
        for line in lines[:150]:
            match = pattern.match(line)
            if match and _WORD_RE.search(match.group("subject")):
                return " ".join(match.group("subject").split()).strip(" ,;")
    return ""


def _title(
    summary: list[str],
    text: str,
    provisions: list[str],
    entry: str = "",
    subjects: list[str] | None = None,
) -> str:
    topical = [s for s in summary if not _HEADING_SEGMENT_RE.match(s)]
    if topical:
        return _shorten(topical[0])
    if entry and text.startswith(entry):
        # A numbered collection entry opens with its title sentence.
        return _shorten(" ".join(text[len(entry) :].split()))
    if subjects:
        # The subject line a body records instead of a case number.
        return _shorten(subjects[0])
    subject = _subject_from_text(text)
    if subject:
        return _shorten(subject)
    if provisions:
        return _shorten("; ".join(provisions))
    return _shorten(summary[0]) if summary else ""


def _attachment_text(source: dict[str, Any]) -> str:
    """Extract the decision full text from ``attachment.content``."""
    content = _attachment(source).get("content")
    if isinstance(content, str):
        return content
    # Fallbacks for feeds that inline the text elsewhere.
    return _first_str(
        source.get("Text"), source.get("content"), source.get("text")
    )


def needs_full_text(source: dict[str, Any]) -> bool:
    """Whether the record's text was cut by entscheidsuche and has a URL."""
    attachment = _attachment(source)
    return bool(_first_str(attachment.get("content_url"))) and is_truncated(
        _attachment_text(source), attachment.get("content_length")
    )


def _case_numbers(source: dict[str, Any]) -> list[str]:
    num = source.get("reference")
    if num is None:
        num = source.get("Num")
    values = num if isinstance(num, list) else [num]
    cleaned = []
    for value in values:
        text = " ".join(str(value).split()) if value is not None else ""
        if text and text.lower() not in {"undefined", "none", "null"}:
            cleaned.append(text)
    return cleaned


def _court_code(source: dict[str, Any]) -> str:
    """Return the court code (``hierarchy[1]``, e.g. ``CH_BGer``)."""
    hierarchy = _hierarchy(source)
    if len(hierarchy) >= 2:
        return hierarchy[1].strip()
    return _first_str(source.get("Spider"))


def _federal_court_number(reference: str) -> str:
    """Write a Federal Supreme Court case number as the court does.

    ``6B_1374/2021`` since 2007; ``1P.573/1999`` before (entscheidsuche
    records ``1P-573/1999``); ``I 106/95`` for the former Federal Insurance
    Court (recorded ``I_106/1995``).
    """
    if match := _BGER_CURRENT_RE.fullmatch(reference):
        return f"{match[1]}_{match[2]}/{match[3]}"
    if match := _BGER_BEFORE_2007_RE.fullmatch(reference):
        return f"{match[1]}.{match[2]}/{match[3]}"
    if match := _EVG_RE.fullmatch(reference):
        return f"{match[1]} {match[2]}/{match[3][2:]}"
    return reference


def _leading_decision_parts(reference: str) -> tuple[int, str, int] | None:
    match = _LEADING_DECISION_RE.fullmatch(reference)
    if not match:
        return None
    part = match[2]
    if part in {"IA", "IB"}:
        part = part[0] + part[1].lower()
    return int(match[1]), part, int(match[3])


def _french_date(day: str) -> str:
    """``2025-10-08`` as ``8 octobre 2025`` (``1er`` for the first)."""
    date = datetime.date.fromisoformat(day)
    first = "1er" if date.day == 1 else str(date.day)
    return f"{first} {_FRENCH_MONTHS[date.month - 1]} {date.year}"


def citation(
    references: list[str],
    lang: str,
    style: CitationStyle = "case_number",
    *,
    authority: str = "",
    day: str | None = None,
) -> str:
    """Return how a lawyer cites the decision.

    Parameters
    ----------
    references
        The record's case numbers (see :func:`split_references`), first is
        primary.
    lang
        Decision language; picks ATF (fr), BGE (de) or DTF (it), and JAAC,
        VPB or GAAC, COMCO or WEKO likewise.
    style
        Citation style of the court (see :class:`EntscheidsucheCourt`).
    authority
        Short name of the authority, for a decision cited by date.
    day
        ISO decision date, for a decision cited by date.

    Returns
    -------
    str
        ``6B_1374/2021``, ``ATF 143 IV 339``, ``UH110338``, ``JAAC 64.92``,
        ``WEKO 22-0429``, ``Conseil fédéral, 8 octobre 2025``... or ``''``.
    """
    if style == "jaac":
        for reference in references:
            if match := _JAAC_RE.fullmatch(reference):
                return f"{_JAAC_PREFIX.get(lang, 'JAAC')} {match[1]}"
    if style == "competition" and references:
        return f"{_COMPETITION_PREFIX.get(lang, 'COMCO')} {references[0]}"
    if style in ("competition", "dated") and not references:
        if day:
            return f"{authority}, {_french_date(day)}"
        return authority
    if not references:
        return ""
    if style == "leading_decision":
        for reference in references:
            parts = _leading_decision_parts(reference)
            if parts:
                volume, part, page = parts
                prefix = _LEADING_DECISION_PREFIX.get(lang, "ATF")
                return f"{prefix} {volume} {part} {page}"
    if style == "federal_court":
        numbers = [_federal_court_number(ref) for ref in references]
        for number in numbers:
            if _BGER_CURRENT_RE.fullmatch(number):
                return number
        return numbers[0]
    return references[0]


def leading_decision_dockets(text: str) -> list[str]:
    """Return the dockets a leading decision (ATF) was published from.

    The Federal Supreme Court publishes an ATF as an extract of a judgment
    that also exists under its docket in ``bundesgericht``; the docket is
    stored in the ATF's ``dockets`` field so research treats both as one
    judgment. Only the header line naming that judgment counts
    (``6B_478/2016 du 8 juin 2017``, ``6B_611/2012 / 6B_693/2012 vom …``,
    ``U 123/04 vom …`` for the former Federal Insurance Court), see
    :func:`lr_research.citations.published_from`.
    """
    dockets: list[str] = []
    for citation in published_from(text):
        if citation.label not in dockets:
            dockets.append(citation.label)
    return dockets


def _match_date(match: re.Match[str]) -> datetime.date | None:
    groups = match.groupdict()
    try:
        if groups.get("nyear"):
            return datetime.date(
                int(groups["nyear"]),
                int(groups["nmonth"]),
                int(groups["nday"]),
            )
        month = _MONTHS.get((groups.get("month") or "").lower())
        if month is None:
            return None
        return datetime.date(int(groups["year"]), month, int(groups["day"]))
    except (TypeError, ValueError):
        return None


def _find_date(
    region: str, patterns: tuple[re.Pattern[str], ...], years: range
) -> datetime.date | None:
    """The first date in ``region`` matched by one of ``patterns``."""
    found: list[tuple[int, datetime.date]] = []
    for pattern in patterns:
        for match in pattern.finditer(region):
            date = _match_date(match)
            if date is not None and date.year in years:
                found.append((match.start(), date))
    return min(found)[1] if found else None


def _date_in_text(text: str, years: range, *, strict: bool) -> str | None:
    """Find the decision date in the head, then the tail of ``text``.

    ``strict`` (year unknown) only accepts a date tied to the decision
    (``Urteil vom …``) near the top, or the closing line of the text.
    """
    head = text[: _STRICT_HEAD_CHARS if strict else _HEAD_CHARS]
    regeste = re.search(r"\bReg(?:este|esto)\b", head)
    if regeste:
        head = head[: regeste.start()]
    head_patterns: tuple[re.Pattern[str], ...] = (
        (_DECISION_DATE_RE,)
        if strict
        else (_DECISION_DATE_RE, _PREPOSITION_DATE_RE)
    )
    tail_patterns = (
        _DECISION_DATE_RE,
        _COURT_COMMA_DATE_RE,
        _ABBREVIATION_DATE_RE,
    )
    tail = text.rstrip()[-(_STRICT_TAIL_CHARS if strict else _TAIL_CHARS) :]
    for region, patterns in (
        (head, head_patterns),
        (tail, tail_patterns),
    ):
        date = _find_date(region, patterns, years)
        if date is not None:
            return date.isoformat()
    return None


def decision_date(
    source: dict[str, Any],
    text: str,
    references: list[str],
    style: CitationStyle,
) -> DecisionDate:
    """Return when the decision was taken, as precisely as it is known.

    A full upstream date other than 1 January is taken as is. Otherwise the
    date is read from the text: for a known year (an ATF or TPF volume, a
    1 January date, which upstream uses when only the year is known) any
    date of that year or the one before in the header or the closing line;
    for an undated record only a date tied to the decision near the top or
    in the closing line. Failing that only the known year is returned. No
    year is guessed from a collection's volume: the ARGVP 1988 volume, for
    one, republishes decisions from 1913 to 1978.
    """
    record_id = _first_str(source.get("id"))
    raw = _first_str(source.get("date"), source.get("Datum"))[:10]
    valid = bool(
        re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw)
    ) and not raw.startswith("0000")
    undated = (
        not valid
        or record_id.endswith(("_nodate", "_0000-00-00"))
        or raw == UNDATED_PLACEHOLDER
    )
    known_year: int | None = None
    if style == "leading_decision":
        for reference in references:
            parts = _leading_decision_parts(reference)
            if parts:
                known_year = parts[0] + _LEADING_DECISION_FIRST_YEAR
                break
    if not undated and not raw.endswith("-01-01"):
        return DecisionDate(raw, int(raw[:4]))
    if known_year is None and not undated:
        known_year = int(raw[:4])
    if known_year is not None:
        day = _date_in_text(
            text, range(known_year - 1, known_year + 1), strict=False
        )
        return DecisionDate(day, int(day[:4]) if day else known_year)
    latest = datetime.date.today().year + 1
    day = _date_in_text(text, range(_FIRST_DECISION_YEAR, latest), strict=True)
    if day:
        return DecisionDate(day, int(day[:4]))
    return DecisionDate(None, None)


def _procedure_type(
    source: dict[str, Any], lang: str, court: EntscheidsucheCourt | None
) -> str:
    """A human-readable court label for the decision."""
    if court is not None:
        return SOURCES_BY_KEY[court.source].label
    return _first_str(
        _localized(source.get("meta"), lang),
        _localized(source.get("title"), lang),
        source.get("Gericht"),
        _court_code(source),
    )


def _canton(source: dict[str, Any]) -> str:
    canton = _first_str(source.get("canton"))
    if not canton:
        hierarchy = _hierarchy(source)
        canton = hierarchy[0] if hierarchy else ""
    return canton.upper()[:2]


def _entry_number(references: list[str]) -> str:
    for reference in references:
        match = _ARGVP_RE.match(reference)
        if match:
            return match.group(1)
    return ""


def split_references(
    references: list[str], text: str, court: EntscheidsucheCourt | None
) -> tuple[list[str], list[str]]:
    """Split a record's ``reference`` values into case numbers and subjects.

    Courts record their case numbers. The bodies cited by JAAC number, file
    number or date (see :class:`EntscheidsucheCourt`) record a subject line
    (``Flügel und Klaviere``), a web page path (the Federal Council) or an
    archive number (the JAAC/VPB's ``150000341``) instead: the subjects are
    kept as such, paths and archive numbers dropped, and the case number is
    read from the head of ``text`` with the court's ``number_pattern``.

    Returns
    -------
    tuple[list[str], list[str]]
        The case numbers (``JAAC 64.92``, ``22-0429``, ``EBVU 21.108``),
        then the subject lines.
    """
    style = court.citation_style if court else "case_number"
    if court is None or style not in ("jaac", "competition", "dated"):
        return references, []
    numbers: list[str] = []
    subjects: list[str] = []
    for reference in references:
        if style == "jaac":
            if match := _JAAC_RE.fullmatch(reference):
                numbers.append(f"JAAC {match[1]}")
        elif not reference.startswith("/"):
            subjects.append(reference)
    if not numbers and court.number_pattern:
        found = re.search(
            court.number_pattern, text[:_NUMBER_HEAD_CHARS], re.MULTILINE
        )
        if found:
            number = " ".join(found[1].split())
            numbers.append(f"JAAC {number}" if style == "jaac" else number)
    return numbers, subjects


def _clean_text(
    text: str, references: list[str], court: EntscheidsucheCourt | None
) -> str:
    text = repair_mojibake(text)
    # Soft hyphens of PDF line breaks split words ("Scheidungs\xad
    # verfahrens"); joining them keeps the words searchable.
    text = _SOFT_HYPHEN_RE.sub("", text)
    text = strip_site_chrome(text, references)
    text = strip_pdf_settings(text)
    if (court is not None and court.collection) or any(
        reference.startswith("TPF ") for reference in references
    ):
        text = trim_collection_entry(text)
    number = _entry_number(references)
    if number:
        text = trim_numbered_entry(text, number)
    return text


# Provisions every Federal Court judgment cites for the appeal itself and
# its costs: they say nothing about what a decision is about.
_BOILERPLATE_PROVISIONS = frozenset(
    {"LTF.42", "LTF.66", "LTF.68", "LTF.78", "LTF.90", "LTF.100"}
)
# Keep the provisions list short enough to read at a glance in the decision
# table (the Document.standards column itself has no length limit).
_MAX_STANDARDS = 20
_MAX_STANDARDS_CHARS = 480
_ISO_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _trim_appendix(text: str, canton: str, collector_name: str) -> str:
    """Cut what some records append after the decision.

    Zurich's digest of the operative part and the statute articles the
    Neuchâtel Tribunal cantonal appends, not its other courts' (see
    :mod:`literev.libs.entscheidsuche_text`).
    """
    if canton == "ZH":
        return trim_zurich_digest(text)
    if collector_name == "ne_tc":
        return trim_neuchatel_appendix(text)
    return text


def _standards(provisions: list[str], text: str, *, federal: bool) -> str:
    """The provisions a decision applies, as ``;``-separated tokens.

    The provisions its abstract lists come first, then the federal articles
    its text cites (``CPP.429``, ``Cst.29``: the catalogue's French
    abbreviation, as Geneva's records spell them), the most cited first,
    without the appeal and costs boilerplate of the Federal Court; at most
    :data:`_MAX_STANDARDS` tokens and :data:`_MAX_STANDARDS_CHARS`
    characters. In a decision that is not ``federal``, an act generated
    from Fedlex counts only when the text gives its SR number or title: its
    abbreviation may be the canton's own act's (``LPers``).
    """
    counts: collections.Counter[str] = collections.Counter()
    first_seen: dict[str, int] = {}
    for found in find_references(text, federal=federal):
        for reference in found.references:
            if not reference.sr or reference.implied:
                continue
            token = f"{reference.act.rstrip('.')}.{reference.article}"
            if token in _BOILERPLATE_PROVISIONS or any(
                char.isspace() for char in token
            ):
                continue
            counts[token] += 1
            first_seen.setdefault(token, found.start)
    cited = sorted(
        counts, key=lambda token: (-counts[token], first_seen[token])
    )
    kept: list[str] = []
    length = 0
    for token in dict.fromkeys([*provisions, *cited]):
        length += len(token) + (1 if kept else 0)
        if len(kept) >= _MAX_STANDARDS or length > _MAX_STANDARDS_CHARS:
            break
        kept.append(token)
    return ";".join(kept)


def geneva_decision_number(
    source: dict[str, Any], text: str, year: int | None
) -> str | None:
    """A Geneva decision's own number, read from the head of its text.

    Parameters
    ----------
    source
        The entscheidsuche record; its ``hierarchy`` picks the series
        (:data:`GENEVA_SERIES`) and its ``reference`` the case numbers on
        whose header line the number stands.
    text
        The decision's text from its start, before cleaning.
    year
        The decision's year, when known.

    Returns
    -------
    str | None
        The number as the header writes it (``ACJC/1352/2025``,
        ``DCSO/868/26``), or ``None`` for a court without a known series or
        a header without such a number (some rulings of 2001-2002, the
        ordinances whose text cites a ruling: « Vu l'arrêt AARP/98/2022 »).
    """
    series = _record_series(source)
    if not series:
        return None
    return find_decision_number(
        text, series, cases=_case_numbers(source), year=year
    )


def _record_series(source: dict[str, Any]) -> tuple[str, ...]:
    """The series of an entscheidsuche record's court, the chamber's first."""
    return next(
        (
            GENEVA_SERIES[code]
            for code in reversed(_hierarchy(source))
            if code in GENEVA_SERIES
        ),
        (),
    )


def source_series(source: str) -> tuple[str, ...]:
    """The series a registered source's court numbers its decisions in.

    Parameters
    ----------
    source
        A source key (``ge_cj_014``).

    Returns
    -------
    tuple[str, ...]
        The :data:`GENEVA_SERIES` of a court cited by its decision number
        (``("ATAS",)``), ``()`` for any other source: its case numbers
        identify a decision only with its decision number (see
        :func:`lr_legal.identity_keys`).
    """
    court = COURTS_BY_SOURCE.get(source)
    if court is None or court.citation_style != "geneva":
        return ()
    return tuple(
        dict.fromkeys(
            series
            for code in court.codes
            for series in GENEVA_SERIES.get(code, ())
        )
    )


def _scraped_at(source: dict[str, Any]) -> str | None:
    """The day entscheidsuche scraped the record (``YYYY-MM-DD``)."""
    match = _ISO_DAY_RE.match(_first_str(source.get("scrapedate")))
    return match.group(0) if match else None


def map_hit(
    source: dict[str, Any],
    *,
    collector_name: str,
    court: EntscheidsucheCourt | None = None,
    full_text: str | None = None,
) -> dict[str, Any] | None:
    """Map an entscheidsuche ``_source`` to the app's ES document schema.

    Parameters
    ----------
    source
        The decision ``_source`` from entscheidsuche.
    collector_name
        Source key / index the document is written to.
    court
        The registered court being imported; resolved from the record when
        omitted.
    full_text
        The complete text extracted from the original document, for records
        whose ``attachment.content`` hit the cap (see
        :func:`needs_full_text`). Without it such a record is indexed with
        its cut text and ``truncated`` set.

    Returns
    -------
    dict[str, Any] | None
        The document, or ``None`` for records without a signature or usable
        text (the collector skips documents that lack ``document_text``).
    """
    signature = _first_str(source.get("id"), source.get("Signatur"))
    if not signature:
        return None
    if court is None:
        court = court_for_record(source)
    case_numbers = _case_numbers(source)
    if full_text is not None:
        text, truncated = full_text, False
    else:
        text = _attachment_text(source)
        truncated = needs_full_text(source)
    original = text[:3000]
    text = _trim_appendix(
        _clean_text(text, case_numbers, court), _canton(source), collector_name
    )
    if not has_usable_text(text):
        return None

    style = court.citation_style if court else "case_number"
    lang = resolve_language(source, text)
    # The abstract is compared with the text before and after cleaning: a
    # page-slice abstract repeats the uncut start.
    summary, provisions = _summarize(
        _localized_abstract(source, lang), (original, text), lang
    )
    date = decision_date(source, text, case_numbers, style)
    case_numbers, subjects = split_references(case_numbers, text, court)
    number = (
        geneva_decision_number(source, original, date.year)
        if style == "geneva"
        else None
    )
    # The registry's canton: the sports tribunals have none ("TA").
    canton = SOURCES_BY_KEY[court.source].canton if court else _canton(source)
    return {
        "record_key": signature,
        "document_text": text,
        # No stored HTML markup from the feed — the plain text renders as the
        # body via the document viewer's raw-text fallback.
        "document": "",
        "collector_name": collector_name,
        "decision_date": date.day,
        "decision_year": date.year,
        "decision_type": case_numbers[0] if case_numbers else "",
        "procedure_type": _procedure_type(source, lang, court),
        "descriptors": "; ".join(subjects)
        or _localized(source.get("title"), lang),
        "standards": _standards(provisions, text, federal=canton == "CH"),
        "result": "",
        "summary": " | ".join(summary),
        "language": lang,
        "court": court.name_for(source) if court else "",
        "canton": canton,
        "citation": number
        or citation(
            case_numbers,
            lang,
            style,
            authority=(court.citation_name or court.court_name)
            if court
            else "",
            day=date.day,
        ),
        "url": _first_str(_attachment(source).get("content_url")),
        "title": _title(
            summary, text, provisions, _entry_number(case_numbers), subjects
        ),
        "truncated": truncated,
        "scraped_at": _scraped_at(source),
        "dockets": (
            leading_decision_dockets(text)
            if style == "leading_decision"
            else []
        ),
    }
