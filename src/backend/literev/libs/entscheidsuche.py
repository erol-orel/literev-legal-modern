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
        "language":     "fr",
        "content_type": "text/html; charset=UTF-8",
        "content_url":  "https://www.entscheidsuche.ch/docs/CH_BGer/....html",
        "content":      "<full extracted text>"
      }
    }

``hierarchy`` is ``[canton, court, chamber]``; a court is identified by
``hierarchy[1]`` (e.g. ``CH_BGer``, ``ZH_OG``). The registered courts are
:data:`FEDERAL_COURTS` and :data:`CANTONAL_COURTS`; each imports into the
Elasticsearch index named after its source key (``literev.libs.sources``).
Bodies published on entscheidsuche.ch but deliberately not registered are
listed with the reason in :data:`UNREGISTERED_CODES`.

Data quirks handled here, all verified against the live data:

* Records without usable text (scanned PDFs, empty placeholders) carry a
  near-empty ``attachment.content`` and a bogus language (``lt``, ``sl``...);
  they are skipped.
* ``attachment.language`` outside de/fr/it (or missing, as for Obwalden) is
  re-detected from the text.
* Undated records have an id ending in ``_nodate`` and the placeholder date
  ``2021-01-01``; their ``decision_date`` is left empty, except for leading
  decisions whose year follows from the volume number.
* Leading decisions (ATF) only carry the volume year as date; the exact date
  is read from the decision header when it is there.
* The Valais records all sit under ``VS_BZG``; the cantonal court's decisions
  are told apart from the district courts' by the ``KGVS`` marker in ``meta``.

This module is pure and unit-tested; the network paging and the indexing live
in the ``import_entscheidsuche`` management command.
"""

from __future__ import annotations

import html
import re

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from literev.libs.sources import SOURCES_BY_KEY

SUPPORTED_LANGUAGES: tuple[str, ...] = ("de", "fr", "it")

# Public Elasticsearch proxy of entscheidsuche.ch (POST ``/_search`` only).
DEFAULT_SOURCE_URL = "https://entscheidsuche.ch/_search_KI.php/elasticsearch"
# Decision indexes on that endpoint (one per scraper, e.g.
# ``entscheidsuche.v2-ch_bger``); everything else is embedding chunks.
DECISION_INDEX_PREFIX = "entscheidsuche.v2-"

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
)

# Records whose text has fewer letters than this are placeholders (scanned PDF
# without OCR, "RÉPUBLIQUE ET CANTON DE GENÈVE POUVOIR JUDICIAIRE", "[...]").
MIN_TEXT_LETTERS = 200

CitationStyle = Literal["case_number", "federal_court", "leading_decision"]


@dataclass(frozen=True, slots=True)
class CourtSelector:
    """Which entscheidsuche records belong to a court.

    Parameters
    ----------
    code
        entscheidsuche ``hierarchy`` code, at court (``ZH_OG``) or chamber
        (``CH_BGE_012``) level.
    meta_token
        When set, only records whose ``meta`` contains this word.
    without_meta_token
        When set, only records whose ``meta`` lacks this word.
    """

    code: str
    meta_token: str = ""
    without_meta_token: str = ""

    def matches(self, source: dict[str, Any]) -> bool:
        """Return whether the record ``source`` is selected."""
        if self.code not in _hierarchy(source):
            return False
        words = _meta_words(source)
        if self.meta_token and self.meta_token.lower() not in words:
            return False
        if self.without_meta_token:
            return self.without_meta_token.lower() not in words
        return True

    def es_filter(self) -> dict[str, Any]:
        """Return the Elasticsearch clause selecting the same records."""
        clause: dict[str, Any] = {
            "filter": [{"term": {"hierarchy": self.code}}]
        }
        if self.meta_token:
            clause["filter"].append(_meta_match(self.meta_token))
        if self.without_meta_token:
            clause["must_not"] = [_meta_match(self.without_meta_token)]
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
        (``federal_court``) or as an ATF/BGE/DTF reference
        (``leading_decision``).
    """

    source: str
    selectors: tuple[CourtSelector, ...]
    name: str = ""
    excluded_codes: tuple[str, ...] = ()
    citation_style: CitationStyle = "case_number"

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
# November 2026), one source per ``hierarchy[1]`` code. The Geneva Cour de
# justice (GE_CJ) is left out: its chambers ship as the chambre_* sources.
CANTONAL_COURTS: tuple[EntscheidsucheCourt, ...] = (
    *(
        _court(code)
        for code in (
            "AG_OG",
            "AG_SVWG",
            "AG_JG",
            "AG_AK",
            "AG_AUK",
            "AI_BZG",
            "AI_XX",
            "AR_OG",
            "AR_KG",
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
            "GE_TAPI",
            "GE_CAPJ",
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
    # entscheidsuche files every Valais decision under VS_BZG (chamber 999,
    # "autres"); VS_TC is empty. The cantonal court's decisions carry "KGVS"
    # in `meta`, the district courts' a "TD..." code (TDSIO, TDMAR, ...).
    EntscheidsucheCourt(
        "vs_tc",
        (CourtSelector("VS_TC"), CourtSelector("VS_BZG", meta_token="KGVS")),
    ),
    EntscheidsucheCourt(
        "vs_bzg", (CourtSelector("VS_BZG", without_meta_token="KGVS"),)
    ),
)

ALL_COURTS: tuple[EntscheidsucheCourt, ...] = (
    *FEDERAL_COURTS,
    *CANTONAL_COURTS,
)
COURTS_BY_SOURCE: dict[str, EntscheidsucheCourt] = {
    court.source: court for court in ALL_COURTS
}

_UPLOAD = "user uploads of mixed origin, without a reliable court"
_ADMINISTRATION = "administrative authority, not a court"

# entscheidsuche ``hierarchy[1]`` codes with documents that are deliberately
# not registered, with the reason. Together with the registered courts this
# covers every code of the live hierarchy aggregation.
UNREGISTERED_CODES: dict[str, str] = {
    "GE_CJ": "overlaps the chambre_* Geneva sources (internal corpus)",
    "OW_OG": "abstracts only: no decision text on entscheidsuche",
    "OW_VB": "abstracts only: no decision text on entscheidsuche",
    "OW_VG": "abstracts only: no decision text on entscheidsuche",
    "ZH_SOBE": "two unidentified records without a case number",
    "TA_DZK": "private sports arbitration, not a state court",
    "TA_SST": "private sports arbitration, not a state court",
    "CH_BR": "Federal Council, " + _ADMINISTRATION,
    "CH_EDÖB": "data protection commissioner, " + _ADMINISTRATION,
    "CH_VB": "federal administration, " + _ADMINISTRATION,
    "CH_WBK": "competition commission, " + _ADMINISTRATION,
    "AG_BG": "building department collection, " + _ADMINISTRATION,
    "AG_BV": _ADMINISTRATION,
    "AG_GB": "land register supervision, " + _ADMINISTRATION,
    "AG_JL": "judicial administration, not a court",
    "AG_RR": "cantonal government, " + _ADMINISTRATION,
    "AG_VB": _ADMINISTRATION,
    "BE_VB": _ADMINISTRATION,
    "LU_AVW": _ADMINISTRATION,
    "LU_BKD": "cantonal department, " + _ADMINISTRATION,
    "LU_GSD": "cantonal department, " + _ADMINISTRATION,
    "LU_JSD": "cantonal department, " + _ADMINISTRATION,
    "LU_RR": "cantonal government, " + _ADMINISTRATION,
    "SG_DEP": "cantonal departments, " + _ADMINISTRATION,
    "VD_SR": "cantonal government, " + _ADMINISTRATION,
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

_TAG_RE = re.compile(r"<[^>]+>")
_ABSTRACT_HEADER_RE = re.compile(r"^\s*(?:Regeste|Regesto|Résumé)\b\s*:?")
_TRANSLATION_NOTE_RE = re.compile(
    r"(?:Diese Zusammenfassung existiert nur auf|"
    r"Questo riassunto esiste solo in|"
    r"Ce résumé existe uniquement en)\s+\w+\.?",
    re.IGNORECASE,
)
_SEGMENT_SPLIT_RE = re.compile(r"\s*;;\s*|\s+\|\s+")
_SUBJECT_HEADING_RE = re.compile(
    r"^\s*(?:Objet|Gegenstand|Oggetto)\s*(?::\s*(?P<inline>.*\S))?\s*$"
)
_TITLE_MAX_CHARS = 200
# A sentence ends at ., ! or ? followed by an upper-case word ("al. 1",
# "let. c" and "Art. 215" do not end one), unless the period closes one of
# these abbreviations (German capitalises nouns: "i.V.m. Art. 3").
_SENTENCE_END_RE = re.compile(r"[.!?]\s+(?=[A-ZÀ-ÖØ-Þ])")
_ABBREVIATIONS = frozenset(
    "art abs al let lit ziff ch cpv lett n nr no consid cons e s p ss ff "
    "seg segg vgl cf bzw resp etc dr me mme m i.v.m z.b u.a d.h i.s sog".split()
)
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
_HEADER_DATE_RE = re.compile(
    r"(?:\b(?:du|vom|del)\s+|\bdell['\u2019]\s*)"
    r"(\d{1,2})(?:er|°|\.)?\s+([^\W\d_]+)\s+(\d{4})\b"
)


def _hierarchy(source: dict[str, Any]) -> list[str]:
    hierarchy = source.get("hierarchy")
    if isinstance(hierarchy, list):
        return [code for code in hierarchy if isinstance(code, str)]
    return []


def _meta_words(source: dict[str, Any]) -> set[str]:
    meta = source.get("meta")
    values = meta.values() if isinstance(meta, dict) else [meta]
    return {
        word.lower()
        for value in values
        if isinstance(value, str)
        for word in re.findall(r"\w+", value)
    }


def _meta_match(token: str) -> dict[str, Any]:
    return {"multi_match": {"query": token, "fields": ["meta.*"]}}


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


def _clean_abstract(value: str) -> str:
    """Strip markup, the ``Regeste`` heading and repeated segments."""
    text = html.unescape(_TAG_RE.sub(" ", value))
    text = _TRANSLATION_NOTE_RE.sub(" ", text)
    text = _ABSTRACT_HEADER_RE.sub("", text)
    segments: list[str] = []
    for segment in _SEGMENT_SPLIT_RE.split(text):
        cleaned = " ".join(segment.split())
        if cleaned and cleaned not in segments:
            segments.append(cleaned)
    return " | ".join(segments)


def _localized_abstract(source: dict[str, Any], lang: str) -> str:
    """The cleaned abstract in ``lang``, falling back to fr/de/it."""
    value = source.get("abstract") or source.get("Abstract")
    if isinstance(value, str):
        return _clean_abstract(value)
    if not isinstance(value, dict):
        return ""
    ordered = [lang] if lang else []
    ordered += ["fr", "de", "it"]
    for key in ordered:
        candidate = value.get(key)
        if isinstance(candidate, str):
            cleaned = _clean_abstract(candidate)
            if cleaned:
                return cleaned
    return ""


def _first_sentence(text: str) -> str:
    for match in _SENTENCE_END_RE.finditer(text):
        head = text[: match.start()]
        last_word = head.rsplit(None, 1)[-1].lower() if head.strip() else ""
        if len(head) < _MIN_SENTENCE_CHARS or last_word in _ABBREVIATIONS:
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
    """Return the ``Objet`` / ``Gegenstand`` / ``Oggetto`` line of a decision.

    Federal decisions state their subject under that heading near the top;
    the first paragraph after it is the subject.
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
            if stripped:
                paragraph.append(stripped)
            elif paragraph:
                break
        return " ".join(" ".join(paragraph).split()).strip(" ,;")
    return ""


def _attachment_text(source: dict[str, Any]) -> str:
    """Extract the decision full text from ``attachment.content``."""
    content = _attachment(source).get("content")
    if isinstance(content, str):
        return content
    # Fallbacks for feeds that inline the text elsewhere.
    return _first_str(
        source.get("Text"), source.get("content"), source.get("text")
    )


def _has_usable_text(text: str) -> bool:
    letters = 0
    for char in text:
        if char.isalpha():
            letters += 1
            if letters >= MIN_TEXT_LETTERS:
                return True
    return False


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


def citation(
    references: list[str], lang: str, style: CitationStyle = "case_number"
) -> str:
    """Return how a lawyer cites the decision.

    Parameters
    ----------
    references
        The record's ``reference`` values (case numbers), first is primary.
    lang
        Decision language; picks ATF (fr), BGE (de) or DTF (it).
    style
        Citation style of the court (see :class:`EntscheidsucheCourt`).

    Returns
    -------
    str
        ``6B_1374/2021``, ``ATF 143 IV 339``, ``UH110338``... or ``''``.
    """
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


def _header_date(text: str, year_range: range) -> str:
    """Find the decision date in the header of a leading decision."""
    header = text[:1500]
    regeste = re.search(r"\bReg(?:este|esto)\b", header)
    if regeste:
        header = header[: regeste.start()]
    for match in _HEADER_DATE_RE.finditer(header):
        day, month_name, year = match.groups()
        month = _MONTHS.get(month_name.lower())
        if month and int(year) in year_range and 1 <= int(day) <= 31:
            return f"{int(year):04d}-{month:02d}-{int(day):02d}"
    return ""


def decision_date(
    source: dict[str, Any],
    text: str,
    references: list[str],
    style: CitationStyle,
) -> str | None:
    """Return the ISO decision date, or ``None`` when it is unknown.

    Undated records (id ending in ``_nodate``, placeholder date upstream)
    return ``None``. Leading decisions are dated from their header
    (``6B_478/2016 du 8 juin 2017``) or, failing that, their volume year.
    """
    record_id = _first_str(source.get("id"))
    raw = _first_str(source.get("date"), source.get("Datum"))[:10]
    undated = record_id.endswith("_nodate") or not raw
    if style != "leading_decision":
        return None if undated else raw
    volume_year = 0
    for reference in references:
        parts = _leading_decision_parts(reference)
        if parts:
            volume_year = parts[0] + _LEADING_DECISION_FIRST_YEAR
            break
    if not volume_year:
        return None if undated else raw
    # Volume N gathers the decisions of year N + 1874, plus a few from the
    # end of the previous year.
    exact = _header_date(text, range(volume_year - 1, volume_year + 1))
    if exact:
        return exact
    if undated or raw.endswith("-01-01"):
        return f"{volume_year:04d}-01-01"
    return raw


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


def map_hit(
    source: dict[str, Any],
    *,
    collector_name: str,
    court: EntscheidsucheCourt | None = None,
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

    Returns
    -------
    dict[str, Any] | None
        The document, or ``None`` for records without a signature or usable
        text (the collector skips documents that lack ``document_text``).
    """
    text = _attachment_text(source)
    signature = _first_str(source.get("id"), source.get("Signatur"))
    if not signature or not _has_usable_text(text):
        return None

    if court is None:
        court = court_for_record(source)
    style = court.citation_style if court else "case_number"
    lang = resolve_language(source, text)
    case_numbers = _case_numbers(source)
    abstract = _localized_abstract(source, lang)
    return {
        "record_key": signature,
        "document_text": text,
        # No stored HTML markup from the feed — the plain text renders as the
        # body via the document viewer's raw-text fallback.
        "document": "",
        "collector_name": collector_name,
        "decision_date": decision_date(source, text, case_numbers, style),
        "decision_type": case_numbers[0] if case_numbers else "",
        "procedure_type": _procedure_type(source, lang, court),
        "descriptors": _localized(source.get("title"), lang),
        "standards": "",
        "result": "",
        "summary": abstract,
        "language": lang,
        "court": court.court_name if court else "",
        "canton": _canton(source),
        "citation": citation(case_numbers, lang, style),
        "url": _first_str(_attachment(source).get("content_url")),
        "title": _shorten(abstract or _subject_from_text(text)),
    }
